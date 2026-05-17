"""CodeWriterAgent — turns a Diagnosis into a concrete Patch.

Single LLM call, structured output. Receives the diagnosis and current
contents of the files-to-modify. Emits whole-file replacements (not diffs)
to keep the output schema robust — the orchestrator applies the changes
to the workspace.

The agent serves two pipelines — CI repair and feature implementation —
which differ only in the upstream agent (Debugger vs Planner) and the
framing of the system prompt. The shared `Diagnosis` shape and the
write-the-files guardrails are identical.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Literal

from ci_agents._shared import (
    parse_json_text,
    record_usage,
)
from ci_agents.models import Patch
from ci_repair.models import TokenUsage
from llm.client import LLMClient

if TYPE_CHECKING:
    from ci_agents.models import Diagnosis
    from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)


_INTRO_CI_REPAIR = (
    "You are the code-writer for an autonomous CI repair system. The "
    "debugger has already analyzed the failure and given you a diagnosis: "
    "the root cause, evidence, the files that need to change, and the "
    "recommended fix. Your job is to write the actual code change."
)

_INTRO_FEATURE = (
    "You are the code-writer for an autonomous feature-implementation "
    "system. The planner has already analyzed the feature spec and given "
    "you a plan: the implementation goal, design rationale, the files to "
    "create or modify, and the recommended implementation. Your job is to "
    "write the actual code that satisfies the test command."
)


def _system_prompt(intent_kind: Literal["ci_repair", "feature_implementation"]) -> str:
    intro = (
        _INTRO_CI_REPAIR if intent_kind == "ci_repair" else _INTRO_FEATURE
    )
    # Deletion is rarely correct for a CI repair (which is fixing a bug)
    # but can be legitimate for a feature (e.g. replacing an old module).
    deletion_guidance = (
        "For `delete`, set `new_content` to null. Deletion is rarely correct "
        "for a CI repair; prefer `replace` or `create`."
        if intent_kind == "ci_repair"
        else "For `delete`, set `new_content` to null. Only delete a file "
        "when the plan explicitly calls for it."
    )
    intent_word = "fix" if intent_kind == "ci_repair" else "implementation"
    return (
        f"{intro}\n\n"
        "You emit a structured Patch as JSON. Each `FileChange` carries "
        "the FULL new content of one file — not a diff. The harness writes "
        "the file verbatim to the workspace.\n\n"
        "Guardrails:\n"
        "  - Touch only the files the plan names in `files_to_modify`, "
        "unless you have a concrete reason from the plan to add a file.\n"
        "  - For `replace`, include the entire file's new contents — not "
        "just the changed lines. The harness has no way to merge a partial "
        "edit.\n"
        "  - For `create`, set `new_content` to the full new file body.\n"
        f"  - {deletion_guidance}\n"
        f"  - Make the smallest change that satisfies the plan. Don't "
        "refactor surrounding code, don't rename variables, don't add "
        f"comments explaining the {intent_word}.\n"
        "  - Don't disable, skip, or otherwise neuter tests to make the "
        "test command pass. The validator runs the test command as-is.\n"
        "  - Don't add error handling, fallbacks, or validation for cases "
        "that can't happen at the plan layer.\n"
        "  - If the plan is wrong and you cannot produce a change, return "
        "an empty `changes` array and explain in `summary`. Better to skip "
        "than to corrupt the workspace."
    )


# Cached so prompt caching key stays stable across calls in the same mode.
_SYSTEM_PROMPTS: dict[str, str] = {
    "ci_repair": _system_prompt("ci_repair"),
    "feature_implementation": _system_prompt("feature_implementation"),
}


_PATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Workspace-relative path.",
                    },
                    "operation": {
                        "type": "string",
                        "enum": ["replace", "create", "delete"],
                    },
                    "new_content": {
                        "type": ["string", "null"],
                        "description": (
                            "Full file content for replace/create. Must be "
                            "null for delete."
                        ),
                    },
                },
                "required": ["path", "operation", "new_content"],
                "additionalProperties": False,
            },
            "maxItems": 12,
        },
        "summary": {
            "type": "string",
            "description": (
                "One paragraph describing the change in plain English. Used "
                "in the PR description."
            ),
        },
    },
    "required": ["changes", "summary"],
    "additionalProperties": False,
}


DEFAULT_MAX_TOKENS = 32_000


class CodeWriterAgent:
    def __init__(
        self,
        *,
        client: LLMClient,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> None:
        self._client = client
        self._max_tokens = max_tokens

    def write_patch(
        self,
        *,
        workspace: WorkspaceHandle,
        diagnosis: Diagnosis,
        user_task: str | None = None,
        usage_sink: TokenUsage | None = None,
        intent_kind: Literal["ci_repair", "feature_implementation"] = "ci_repair",
    ) -> Patch:
        file_contents = self._fetch_target_files(workspace, diagnosis.files_to_modify)
        user_message = _build_user_message(
            diagnosis=diagnosis,
            file_contents=file_contents,
            user_task=user_task,
            intent_kind=intent_kind,
        )

        # CodeWriter can emit large output (full file contents). Stream
        # so we don't trip the SDK's HTTP timeout guard at high max_tokens.
        completion = self._client.complete_json(
            system=_SYSTEM_PROMPTS[intent_kind],
            user=user_message,
            json_schema=_PATCH_SCHEMA,
            max_tokens=self._max_tokens,
            stream=True,
            schema_name="Patch",
        )

        record_usage(usage_sink, completion.usage)
        data = parse_json_text(completion.text, agent_name="CodeWriterAgent")
        return Patch.model_validate(data)

    # ----- helpers -------------------------------------------------------

    def _fetch_target_files(
        self, workspace: WorkspaceHandle, paths: list[str]
    ) -> list[tuple[str, str | None]]:
        """Returns [(path, content_or_None)] for each file in files_to_modify.

        None content means the file does not exist yet — the code writer
        should `create` it.
        """
        out: list[tuple[str, str | None]] = []
        for path in paths:
            try:
                raw = workspace.read_file(path)
            except FileNotFoundError:
                out.append((path, None))
                continue
            except Exception as exc:  # noqa: BLE001
                log.warning("code_writer: unreadable %s: %s", path, exc)
                out.append((path, None))
                continue
            try:
                out.append((path, raw.decode("utf-8")))
            except UnicodeDecodeError:
                log.warning("code_writer: non-utf8 %s; treating as new file", path)
                out.append((path, None))
        return out


def _build_user_message(
    *,
    diagnosis: Diagnosis,
    file_contents: list[tuple[str, str | None]],
    user_task: str | None,
    intent_kind: Literal["ci_repair", "feature_implementation"] = "ci_repair",
) -> str:
    if intent_kind == "ci_repair":
        header, root_label, action_label = (
            "## Diagnosis",
            "Root cause",
            "Recommended fix",
        )
    else:
        header, root_label, action_label = (
            "## Plan",
            "Implementation goal",
            "Recommended implementation",
        )
    parts = [
        header,
        "",
        f"**{root_label}:** {diagnosis.root_cause_hypothesis}",
        "",
        f"**{action_label}:** {diagnosis.recommended_fix}",
        "",
        f"**Confidence:** {diagnosis.confidence:.2f}",
    ]
    if diagnosis.evidence:
        parts.extend(["", "### Evidence"])
        for ev in diagnosis.evidence:
            parts.append(f"- {ev.statement} _(source: {ev.source})_")

    parts.extend(
        [
            "",
            "## Files to modify",
            "Their current contents are below. Emit full replacement bodies, "
            "not diffs.",
        ]
    )
    for path, content in file_contents:
        if content is None:
            parts.extend(
                [
                    "",
                    f"### `{path}` (does not exist yet — use `create`)",
                ]
            )
        else:
            parts.extend(
                [
                    "",
                    f"### `{path}`",
                    "```",
                    content,
                    "```",
                ]
            )

    if user_task:
        parts.extend(["", "## Operator note", user_task.strip()])

    parts.extend(
        [
            "",
            "Produce the patch as a JSON object matching the schema. "
            "No prose outside the JSON.",
        ]
    )
    return "\n".join(parts)

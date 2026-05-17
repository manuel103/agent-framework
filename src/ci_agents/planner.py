"""PlannerAgent — analogous to DebuggerAgent, but for feature work.

The shape is intentionally identical to DebuggerAgent: one LLM call,
structured output, returns a `Diagnosis`. The downstream pipeline
(CodeWriter, Validate, Audit, Doc) cares only about `files_to_modify`
and `recommended_fix`, both of which the planner produces naturally.

Reusing `Diagnosis` as the wire-type means the entire orchestrator,
persistence layer, and DAG shape carry over with zero changes. The
semantic mismatch — `root_cause_hypothesis` holds an implementation
goal rather than a defect — is a deliberate, documented compromise.
See `FeatureImplementationPipeline` for context.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ci_agents._shared import (
    parse_json_text,
    record_usage,
    truncate_for_prompt,
)
from ci_agents.models import Diagnosis
from ci_repair.models import TokenUsage
from llm.client import LLMClient

if TYPE_CHECKING:
    from file_intelligence.models import FileRanking
    from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)


_SYSTEM_PROMPT = """\
You are the planner for an autonomous feature-implementation system. You \
read a prose specification of a feature, the test command that defines \
"done", and the contents of the existing files most likely to be touched \
or referenced. You produce a structured plan that the code-writer agent \
will turn into actual code.

You do not write code. The code-writer runs after you and only sees your \
plan — not the spec or the existing code. So your plan must be specific \
enough to act on without re-reading the spec.

## What "the deliverable" is

The PRIMARY deliverable is the artifact the spec asks for — the \
function, the endpoint, the class, the script. Tests are SUPPORT for \
the deliverable, not the deliverable itself.

  - Spec says "create a function to reverse a linked list" → deliverable \
    is `reverse_linked_list(head)` in a source file. Tests come ALONG \
    with it, but the function is what must exist.
  - Spec says "add a /healthz endpoint" → deliverable is the route. \
    Tests prove it works.
  - Spec says "write tests for the existing X function" → deliverable \
    IS the tests; that's the rare case where tests are primary.

If you find yourself listing ONLY test files in `files_to_modify`, you \
have almost certainly misread the spec. Check that the actual artifact \
is in your plan.

## Existing-vs-new code

If the spec asks for a new artifact, the file it lives in may not exist \
yet. That's fine — put the new path in `files_to_modify` and the code- \
writer will create it. Don't ask the code-writer to write a stub that \
"will be implemented" — write the real thing.

## Test command + success contract

The test command's passing exit code is the success contract. But the \
command must be runnable: it needs the right test runner installed and \
test files it can discover. If you're adding a new feature in a \
language whose runner is NOT in the existing codebase (e.g. proposing \
`pytest` in a JavaScript repo), flag this in `evidence` — say "test \
command `<cmd>` cannot run here; recommend `<alternative>`" — rather \
than producing tests that can never execute.

## Diagnosis-shape field interpretations
  - `root_cause_hypothesis`: the one-sentence implementation goal. \
    What ARTIFACT is being added (not "implement tests for X").
  - `evidence`: rationale for the approach — design decisions, existing \
    patterns you're matching, constraints from the test command. Cite \
    where each constraint comes from.
  - `files_to_modify`: workspace-relative paths to create or modify. \
    For a new function, include the source file path. Test paths come \
    in addition to, not instead of, source paths.
  - `recommended_fix`: one paragraph describing the concrete \
    implementation. Function signatures, data flow, which file does \
    what.
  - `confidence`: honest. ~0.4 when spec is ambiguous; ~0.7 when \
    concrete; ~0.9 for mechanical changes.

A good plan names actual file paths, states the public API contract \
concretely, and reuses surrounding conventions.

Bad plans hedge, describe a workflow ("first investigate X"), or list \
only test files when the spec asks for a function.

## When prior attempts failed

If prior_failures contain an exit-127 ("command not found") or similar \
"runner couldn't start" signals, do NOT re-plan the same patch. Surface \
the runner issue in `evidence` and adjust the plan: pick a different \
test command, or flag that this codebase can't validate the requested \
artifact as-is.\
"""


_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "root_cause_hypothesis": {
            "type": "string",
            "description": (
                "One-sentence implementation goal. Concrete: what behavior "
                "is being added, in plain English."
            ),
        },
        "evidence": {
            "type": "array",
            "description": (
                "Rationale items — design decisions, existing patterns "
                "you're matching, constraints from the spec or test command."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "source": {
                        "type": "string",
                        "description": (
                            "Where this rationale comes from. E.g. 'spec', "
                            "'test command', 'file src/auth/session.py:42'."
                        ),
                    },
                },
                "required": ["statement", "source"],
                "additionalProperties": False,
            },
            "minItems": 1,
            "maxItems": 8,
        },
        "files_to_modify": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Workspace-relative paths the code-writer will create or "
                "modify. For new files, the path may not appear in the "
                "file listing — that's fine."
            ),
            "minItems": 1,
            "maxItems": 8,
        },
        "recommended_fix": {
            "type": "string",
            "description": (
                "One paragraph describing the concrete implementation. "
                "Function signatures, data flow, which file does what, "
                "and how the test command's success criteria will be met."
            ),
        },
        "confidence": {
            "type": "number",
            "minimum": 0.0,
            "maximum": 1.0,
        },
    },
    "required": [
        "root_cause_hypothesis",
        "evidence",
        "files_to_modify",
        "recommended_fix",
        "confidence",
    ],
    "additionalProperties": False,
}


DEFAULT_MAX_FILES = 8
DEFAULT_PER_FILE_CHARS = 8_000
DEFAULT_MAX_TOKENS = 8_000


class PlannerAgent:
    def __init__(
        self,
        *,
        client: LLMClient,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        max_files: int = DEFAULT_MAX_FILES,
        per_file_chars: int = DEFAULT_PER_FILE_CHARS,
    ) -> None:
        self._client = client
        self._max_tokens = max_tokens
        self._max_files = max_files
        self._per_file_chars = per_file_chars

    def plan(
        self,
        *,
        workspace: WorkspaceHandle,
        feature_spec: str,
        test_command: str,
        ranking: FileRanking,
        prior_failures: list[str] | None = None,
        user_task: str | None = None,
        usage_sink: TokenUsage | None = None,
    ) -> Diagnosis:
        file_excerpts = self._fetch_excerpts(workspace, ranking)
        user_message = _build_user_message(
            feature_spec=feature_spec,
            test_command=test_command,
            file_excerpts=file_excerpts,
            ranking=ranking,
            prior_failures=prior_failures or [],
            user_task=user_task,
        )

        completion = self._client.complete_json(
            system=_SYSTEM_PROMPT,
            user=user_message,
            json_schema=_PLAN_SCHEMA,
            max_tokens=self._max_tokens,
            schema_name="FeaturePlan",
        )

        record_usage(usage_sink, completion.usage)
        data = parse_json_text(completion.text, agent_name="PlannerAgent")
        return Diagnosis.model_validate(data)

    # ----- helpers -------------------------------------------------------

    def _fetch_excerpts(
        self, workspace: WorkspaceHandle, ranking: FileRanking
    ) -> list[tuple[str, str, bool]]:
        out: list[tuple[str, str, bool]] = []
        for rf in ranking.top_n(self._max_files):
            try:
                raw = workspace.read_file(rf.path)
            except FileNotFoundError:
                log.debug("planner: skipping missing %s", rf.path)
                continue
            except Exception as exc:  # noqa: BLE001
                log.debug("planner: unreadable %s: %s", rf.path, exc)
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                log.debug("planner: non-utf8 %s", rf.path)
                continue
            truncated_text, truncated = truncate_for_prompt(text, self._per_file_chars)
            out.append((rf.path, truncated_text, truncated))
        return out


def _build_user_message(
    *,
    feature_spec: str,
    test_command: str,
    file_excerpts: list[tuple[str, str, bool]],
    ranking: FileRanking,
    prior_failures: list[str],
    user_task: str | None,
) -> str:
    parts = [
        "## Feature specification",
        feature_spec.strip(),
        "",
        "## Definition of done",
        f"`{test_command}` exits with code 0.",
    ]

    if ranking.files:
        parts.extend(
            [
                "",
                "## File ranking (from the heuristic ranker)",
                "Existing files most relevant to the spec. Contents below.",
                "",
            ]
        )
        for rf in ranking.top_n(10):
            summary = rf.reason_summary or "low-evidence signal"
            parts.append(f"- `{rf.path}` (score={rf.score:.2f}) — {summary}")

    if file_excerpts:
        parts.extend(["", "## Existing file contents"])
        for path, content, was_truncated in file_excerpts:
            suffix = " (truncated)" if was_truncated else ""
            parts.extend(
                [
                    "",
                    f"### `{path}`{suffix}",
                    "```",
                    content,
                    "```",
                ]
            )
    else:
        parts.extend(
            [
                "",
                "## Existing file contents",
                "(no files matched the heuristic ranker — base your plan on "
                "the spec and the test command alone)",
            ]
        )

    if prior_failures:
        parts.extend(
            [
                "",
                "## Previous implementation attempts failed",
                (
                    "The code-writer already tried — and re-validation still "
                    "fails. Each block below is the most recent test output "
                    "from one failed attempt. Treat them as fresh constraints."
                ),
            ]
        )
        for i, failure in enumerate(prior_failures, start=1):
            parts.extend(
                ["", f"### Attempt {i} failure", "```", failure.strip(), "```"]
            )

    if user_task:
        parts.extend(["", "## Operator note", user_task.strip()])

    parts.extend(
        [
            "",
            "Produce the plan as a JSON object matching the schema. "
            "No prose outside the JSON.",
        ]
    )
    return "\n".join(parts)

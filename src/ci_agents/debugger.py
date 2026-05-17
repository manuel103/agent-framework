"""DebuggerAgent — analyzes the failure and produces a structured Diagnosis.

Single LLM call, structured output. Reads the top-ranked files via the
workspace before calling Claude so the model has the actual source rather
than the file ranker's reason summaries.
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
You are the debugger for an autonomous CI repair system. You read a failing \
CI log, the test command that defines success, and the contents of the \
files most likely to be implicated. You produce a structured diagnosis: \
the root cause hypothesis, the supporting evidence, the files that need \
to change, the recommended fix, and your honest confidence.

You do not write code. The code-writer agent runs after you and only sees \
your diagnosis — not the log. So your diagnosis must be specific enough \
to act on without re-reading the failure.

A good diagnosis:
  - states the defect concretely (the wrong return value, the missing \
    error case, the off-by-one, etc.), not "there's a bug in X".
  - lists evidence from the failure log AND the file contents — not just \
    the log.
  - names the actual file paths to modify, not a class of files.
  - states the recommended fix as a specific change, not "fix the bug".
  - reports honest confidence: ~0.3 when guessing, ~0.7 when the failure \
    clearly points at one file and you've read it, ~0.9 when the assertion \
    and the code obviously contradict.

Bad diagnoses restate the failure ("the test failed because the assertion \
failed"), have empty evidence, or recommend a workflow ("look at the auth \
module") instead of a change.

If prior attempts failed, treat their failure output as authoritative — \
revise your hypothesis, do not double down.\
"""


_DIAGNOSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "root_cause_hypothesis": {
            "type": "string",
            "description": (
                "One sentence stating the defect concretely. Falsifiable. "
                "Not a restatement of the failure."
            ),
        },
        "evidence": {
            "type": "array",
            "description": (
                "Concrete facts supporting the hypothesis. Each entry pairs "
                "a statement with where it comes from."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "source": {
                        "type": "string",
                        "description": (
                            "Where this fact comes from. E.g. 'stack trace', "
                            "'test assertion', 'file content src/auth/session.py:42'."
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
                "Workspace-relative paths the code-writer will change. Use "
                "paths exactly as they appear in the file listing below."
            ),
            "minItems": 1,
            "maxItems": 6,
        },
        "recommended_fix": {
            "type": "string",
            "description": (
                "One paragraph describing the change. Be specific about "
                "the code-level edit, not the workflow."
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


DEFAULT_MAX_FILES = 5
DEFAULT_PER_FILE_CHARS = 8_000
DEFAULT_MAX_TOKENS = 8_000


class DebuggerAgent:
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

    def diagnose(
        self,
        *,
        workspace: WorkspaceHandle,
        ci_log: str,
        test_command: str,
        ranking: FileRanking,
        prior_failures: list[str] | None = None,
        user_task: str | None = None,
        usage_sink: TokenUsage | None = None,
    ) -> Diagnosis:
        file_excerpts = self._fetch_excerpts(workspace, ranking)
        user_message = _build_user_message(
            ci_log=ci_log,
            test_command=test_command,
            file_excerpts=file_excerpts,
            ranking=ranking,
            prior_failures=prior_failures or [],
            user_task=user_task,
        )

        completion = self._client.complete_json(
            system=_SYSTEM_PROMPT,
            user=user_message,
            json_schema=_DIAGNOSIS_SCHEMA,
            max_tokens=self._max_tokens,
            schema_name="Diagnosis",
        )

        record_usage(usage_sink, completion.usage)
        data = parse_json_text(completion.text, agent_name="DebuggerAgent")
        return Diagnosis.model_validate(data)

    # ----- helpers -------------------------------------------------------

    def _fetch_excerpts(
        self, workspace: WorkspaceHandle, ranking: FileRanking
    ) -> list[tuple[str, str, bool]]:
        """Returns [(path, content, truncated)] for the top ranked files."""
        out: list[tuple[str, str, bool]] = []
        for rf in ranking.top_n(self._max_files):
            try:
                raw = workspace.read_file(rf.path)
            except FileNotFoundError:
                log.debug("debugger: skipping missing %s", rf.path)
                continue
            except Exception as exc:  # noqa: BLE001
                log.debug("debugger: unreadable %s: %s", rf.path, exc)
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                log.debug("debugger: non-utf8 %s", rf.path)
                continue
            truncated_text, truncated = truncate_for_prompt(text, self._per_file_chars)
            out.append((rf.path, truncated_text, truncated))
        return out


def _build_user_message(
    *,
    ci_log: str,
    test_command: str,
    file_excerpts: list[tuple[str, str, bool]],
    ranking: FileRanking,
    prior_failures: list[str],
    user_task: str | None,
) -> str:
    parts = [
        "## Validation command",
        f"`{test_command}`",
        "",
        "## Failing output",
        "```",
        ci_log.strip(),
        "```",
    ]

    if ranking.files:
        parts.extend(
            [
                "",
                "## File ranking (from the heuristic ranker)",
                "Top files by relevance. The actual contents are below.",
                "",
            ]
        )
        for rf in ranking.top_n(10):
            summary = rf.reason_summary or "low-evidence signal"
            parts.append(f"- `{rf.path}` (score={rf.score:.2f}) — {summary}")

    if file_excerpts:
        parts.extend(["", "## File contents"])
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
                "## File contents",
                "(no files could be fetched — base your diagnosis on the log alone)",
            ]
        )

    if prior_failures:
        parts.extend(
            [
                "",
                "## Previous repair attempts failed",
                (
                    "The codewriter already tried — and re-validation still "
                    "fails. Each block below is the most recent test output "
                    "from one failed attempt. Treat them as fresh evidence."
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
            "Produce the diagnosis as a JSON object matching the schema. "
            "No prose outside the JSON.",
        ]
    )
    return "\n".join(parts)

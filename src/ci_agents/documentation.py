"""DocumentationAgent — produces a PR-ready summary of the repair.

Runs as the final node after a successful repair. Takes the diagnosis,
patch summary, validation evidence, and audit result, and emits content
the operator can drop into a PR description.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ci_agents._shared import (
    parse_json_text,
    record_usage,
)
from ci_agents.models import RepairDocumentation
from ci_repair.models import TokenUsage
from llm.client import LLMClient

if TYPE_CHECKING:
    from ci_agents.models import AuditResult, Diagnosis, Patch

log = logging.getLogger(__name__)


_SYSTEM_PROMPT = """\
You write the PR description for an autonomous CI repair. Your output is \
read by a human reviewer who didn't see the run — give them everything \
they need to decide whether to merge.

A good PR description:
  - states what changed in one sentence, in the title.
  - explains the root cause briefly — not the failure symptom, the \
    underlying defect.
  - describes what the fix does and why it's the right fix.
  - shows test evidence (the validation command that now passes).
  - flags any risk the security auditor noted.

A bad PR description restates the diagnosis verbatim, hand-waves the fix, \
or omits the validation evidence.

Use a direct, professional tone. No emojis. No marketing language.\
"""


_DOCUMENTATION_SCHEMA = {
    "type": "object",
    "properties": {
        "pr_title": {
            "type": "string",
            "description": (
                "Under 70 chars. Present tense, imperative mood "
                "('Fix expired session handling in validateSession')."
            ),
        },
        "pr_description": {
            "type": "string",
            "description": (
                "Full PR body in markdown. Should include sections for "
                "Summary, Root cause, Fix, Validation, and Risk notes."
            ),
        },
        "root_cause_summary": {"type": "string"},
        "fix_summary": {"type": "string"},
        "test_evidence": {
            "type": "string",
            "description": (
                "How we know the fix works — the validation command and "
                "that it now exits zero."
            ),
        },
        "risk_notes": {
            "type": "string",
            "description": (
                "Notes from the security auditor and the diagnosis "
                "confidence. Empty string if nothing to flag."
            ),
        },
    },
    "required": [
        "pr_title",
        "pr_description",
        "root_cause_summary",
        "fix_summary",
        "test_evidence",
        "risk_notes",
    ],
    "additionalProperties": False,
}


DEFAULT_MAX_TOKENS = 4_000


class DocumentationAgent:
    def __init__(
        self,
        *,
        client: LLMClient,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> None:
        self._client = client
        self._max_tokens = max_tokens

    def document(
        self,
        *,
        diagnosis: Diagnosis,
        patch: Patch,
        audit: AuditResult,
        test_command: str,
        diff: str,
        usage_sink: TokenUsage | None = None,
    ) -> RepairDocumentation:
        user_message = _build_user_message(
            diagnosis=diagnosis,
            patch=patch,
            audit=audit,
            test_command=test_command,
            diff=diff,
        )

        completion = self._client.complete_json(
            system=_SYSTEM_PROMPT,
            user=user_message,
            json_schema=_DOCUMENTATION_SCHEMA,
            max_tokens=self._max_tokens,
            schema_name="RepairDocumentation",
        )

        record_usage(usage_sink, completion.usage)
        data = parse_json_text(completion.text, agent_name="DocumentationAgent")
        return RepairDocumentation.model_validate(data)


_DIFF_MAX_CHARS = 12_000


def _build_user_message(
    *,
    diagnosis: Diagnosis,
    patch: Patch,
    audit: AuditResult,
    test_command: str,
    diff: str,
) -> str:
    risks_section = (
        "\n".join(
            f"- **{r.severity.value}** [{r.category}]: {r.detail}"
            for r in audit.risks
        )
        or "(none)"
    )

    diff_snippet = diff
    truncated = False
    if len(diff_snippet) > _DIFF_MAX_CHARS:
        diff_snippet = diff_snippet[:_DIFF_MAX_CHARS] + "\n... [truncated]"
        truncated = True

    parts = [
        "## Diagnosis",
        f"**Root cause:** {diagnosis.root_cause_hypothesis}",
        "",
        f"**Recommended fix:** {diagnosis.recommended_fix}",
        "",
        f"**Confidence:** {diagnosis.confidence:.2f}",
        "",
        "## Patch summary",
        patch.summary,
        "",
        "## Files changed",
    ]
    for change in patch.changes:
        parts.append(f"- `{change.path}` ({change.operation.value})")

    parts.extend(
        [
            "",
            "## Validation",
            f"Command: `{test_command}`",
            "Result: passed (exit code 0).",
            "",
            "## Security audit",
            f"approved: {audit.approved}",
            f"notes: {audit.notes or '(none)'}",
            "",
            "### Risks",
            risks_section,
            "",
            "## Diff",
            "```diff" + (" (truncated)" if truncated else ""),
            diff_snippet,
            "```",
            "",
            "Produce the documentation as a JSON object matching the schema. "
            "No prose outside the JSON.",
        ]
    )
    return "\n".join(parts)

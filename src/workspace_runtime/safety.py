import re
import shlex
from dataclasses import dataclass, field

from workspace_runtime.models import CommandVerdict, SafetyDecision

DEFAULT_ALLOWED_PATTERNS: tuple[str, ...] = (
    # Node ecosystem
    r"^npm\s+(install|ci|test|run\s+\S+)(\s+.*)?$",
    r"^yarn(\s+(install|test|run\s+\S+|\S+))?$",
    r"^pnpm\s+(install|test|run\s+\S+|\S+)(\s+.*)?$",
    # Python
    r"^pytest(\s+.*)?$",
    r"^python\s+-m\s+\S+(\s+.*)?$",
    r"^pip\s+install\s+-r\s+\S+$",
    r"^ruff\s+(check|format)(\s+.*)?$",
    r"^mypy(\s+.*)?$",
    # JVM
    r"^mvn\s+(test|verify|compile|clean)(\s+.*)?$",
    r"^gradle\s+(test|build|check)(\s+.*)?$",
    # Go / Rust
    r"^go\s+(test|build|vet|fmt)(\s+.*)?$",
    r"^cargo\s+(test|build|check|fmt|clippy)(\s+.*)?$",
    # Read-only inspection
    r"^git\s+(status|diff|log|show|branch|rev-parse|ls-files|config\s+--get)(\s+.*)?$",
    r"^ls(\s+.*)?$",
    r"^pwd$",
    r"^cat\s+\S+$",
    r"^head(\s+.*)?$",
    r"^tail(\s+.*)?$",
    r"^grep\s+.*",
    r"^rg\s+.*",
    r"^find\s+\S+(\s+.*)?$",
    r"^echo\s+.*",
    r"^wc(\s+.*)?$",
    r"^which\s+\S+$",
    # Git write ops the agent needs
    r"^git\s+(add|commit|checkout|reset|clean|stash)(\s+.*)?$",
)

DEFAULT_DENIED_PATTERNS: tuple[str, ...] = (
    r"\brm\s+-[a-z]*r[a-z]*f?\b",
    r"\brm\s+-[a-z]*f[a-z]*r?\b",
    r"\bsudo\b",
    r"\bsu\s+",
    r"\bcurl\b[^|]*\|\s*(sh|bash|zsh)",
    r"\bwget\b[^|]*\|\s*(sh|bash|zsh)",
    r"\bchmod\s+[0-7]*777",
    r"\bchown\b",
    r"/var/run/docker\.sock",
    r"\bdocker\s+",
    r":\(\)\s*\{",
    r">\s*/dev/sd[a-z]",
    r">\s*/dev/nvme",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\bnc\s+",
    r"\bnetcat\b",
    r"\bssh\s+",
    r"\bscp\s+",
    r"\brsync\s+.*::",
    r"\b/etc/(passwd|shadow|sudoers)",
    r"\bcrontab\b",
    r"\bsystemctl\b",
    r"\bservice\s+",
    r"\bkill(all)?\s+-9",
    r"\b(aws|gcloud|az)\s+",
)


@dataclass
class CommandSafety:
    """Decides whether a command may run inside a workspace.

    Decision order:
      1. If any denied pattern matches anywhere in the command → DENIED.
      2. If the (stripped) command matches an allowed pattern → ALLOWED.
      3. Otherwise → REQUIRES_APPROVAL.

    Shell metacharacters (`;`, `&&`, `||`, `|`, backticks, `$(...)`) force
    REQUIRES_APPROVAL even when each segment would be allowed in isolation,
    because a denied subcommand could otherwise hide behind a chain.
    """

    allowed_patterns: tuple[str, ...] = field(default_factory=lambda: DEFAULT_ALLOWED_PATTERNS)
    denied_patterns: tuple[str, ...] = field(default_factory=lambda: DEFAULT_DENIED_PATTERNS)

    _SHELL_CHAINS = re.compile(r"(;|&&|\|\||(?<!\|)\|(?!\|)|`|\$\()")

    def __post_init__(self) -> None:
        self._allowed = [re.compile(p) for p in self.allowed_patterns]
        self._denied = [re.compile(p) for p in self.denied_patterns]

    def evaluate(self, command: str) -> SafetyDecision:
        stripped = command.strip()
        if not stripped:
            return SafetyDecision(
                verdict=CommandVerdict.DENIED,
                reason="empty command",
            )

        for pat in self._denied:
            if pat.search(stripped):
                return SafetyDecision(
                    verdict=CommandVerdict.DENIED,
                    matched_rule=pat.pattern,
                    reason="matches denied pattern",
                )

        if self._SHELL_CHAINS.search(stripped):
            return SafetyDecision(
                verdict=CommandVerdict.REQUIRES_APPROVAL,
                reason="command uses shell chaining or substitution",
            )

        for pat in self._allowed:
            if pat.match(stripped):
                return SafetyDecision(
                    verdict=CommandVerdict.ALLOWED,
                    matched_rule=pat.pattern,
                )

        return SafetyDecision(
            verdict=CommandVerdict.REQUIRES_APPROVAL,
            reason="no allow rule matched",
        )

    @staticmethod
    def normalize(command: str | list[str]) -> str:
        if isinstance(command, list):
            return shlex.join(command)
        return command


def default_safety() -> CommandSafety:
    return CommandSafety()

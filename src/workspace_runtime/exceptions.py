class RuntimeError(Exception):
    """Base class for workspace runtime errors."""


class CommandDeniedError(RuntimeError):
    def __init__(self, command: str, reason: str) -> None:
        super().__init__(f"command denied: {reason}: {command!r}")
        self.command = command
        self.reason = reason


class CommandTimeoutError(RuntimeError):
    def __init__(self, command: str, timeout: float) -> None:
        super().__init__(f"command timed out after {timeout}s: {command!r}")
        self.command = command
        self.timeout = timeout


class WorkspaceNotReadyError(RuntimeError):
    pass


class WorkspaceDestroyedError(RuntimeError):
    pass


class ImageMissingError(RuntimeError):
    pass

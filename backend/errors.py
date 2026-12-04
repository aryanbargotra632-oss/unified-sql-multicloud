"""Application-level exceptions carrying a friendly message and an HTTP status."""


class AppError(Exception):
    """An error that is safe to show to end users (no tracebacks, no internals)."""

    def __init__(self, code, message, status=400, hint=None, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.hint = hint
        self.details = details

    def to_dict(self):
        out = {"code": self.code, "message": self.message}
        if self.hint:
            out["hint"] = self.hint
        if self.details:
            out["details"] = self.details
        return out

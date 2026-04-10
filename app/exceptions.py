"""Custom exceptions for SF Admin application."""

from __future__ import annotations

from typing import Any


class SFAdminError(Exception):
    """Base exception for SF Admin application."""

    def __init__(self, message: str, **context: Any) -> None:
        self.message = message
        self.context = context
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "error": self.__class__.__name__,
            "message": self.message,
            **self.context,
        }


class AuthenticationError(SFAdminError):
    """Raised when authentication fails."""

    pass


class SessionError(SFAdminError):
    """Raised when session management fails."""

    pass


class ExportError(SFAdminError):
    """Raised when data export fails."""

    pass


class APIError(SFAdminError):
    """Raised when external API call fails."""

    def __init__(self, message: str, status_code: int | None = None, **context: Any) -> None:
        self.status_code = status_code
        super().__init__(message, status_code=status_code, **context)


class ConfigurationError(SFAdminError):
    """Raised when configuration is invalid."""

    pass


class ValidationError(SFAdminError):
    """Raised when input validation fails."""

    pass


class LLMError(SFAdminError):
    """Raised when LLM API call fails."""

    pass
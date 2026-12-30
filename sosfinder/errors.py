"""Errors raised by the SOSfinder client."""

from __future__ import annotations

from typing import Any, Optional


class SOSfinderError(Exception):
    """Base class for every error this package raises."""

    def __init__(self, message: str, status: Optional[int] = None, body: Any = None):
        super().__init__(message)
        self.status = status
        self.body = body


class AuthenticationError(SOSfinderError):
    """The API key is missing, unknown or revoked."""


class PaymentRequiredError(SOSfinderError):
    """The API answered 402: usually no credits left, or a key it won't accept."""


class RateLimitError(SOSfinderError):
    """Too many requests at once, and retrying didn't help. Slow down."""


class InvalidRequestError(SOSfinderError):
    """A parameter is missing or wrong, or the state isn't supported."""


class APIError(SOSfinderError):
    """The API failed or couldn't be reached."""

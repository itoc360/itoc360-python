"""Exceptions raised by the ITOC360 SDK."""

from __future__ import annotations

__all__ = [
    "APIError",
    "ITOC360Error",
    "MissingTokenError",
    "TransportError",
    "ValidationError",
]


class ITOC360Error(Exception):
    """Base class for every error this package raises."""


class MissingTokenError(ITOC360Error, ValueError):
    """Raised when a :class:`~itoc360.Client` is created without a token.

    It subclasses :class:`ValueError` as well, so code that guards constructor
    arguments generically still catches it.
    """


class TransportError(ITOC360Error):
    """Raised when the request never produced an HTTP response.

    A refused connection, a DNS failure, a TLS problem or a timeout all end up
    here. The original exception is available as ``__cause__``.
    """


class ValidationError(ITOC360Error):
    """Raised when an :class:`~itoc360.Alert` cannot be sent as written.

    The request is rejected locally and never reaches ITOC360.
    """

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        """Name of the offending :class:`~itoc360.Alert` field."""

        self.message = message
        """What is wrong with it."""

        super().__init__(f"invalid alert: {field}: {message}")


class APIError(ITOC360Error):
    """Raised when ITOC360 answers with a non-2xx status.

    :attr:`message` carries the server's own explanation when the response body
    is the documented ``{"error": "..."}`` object, and a short generic
    description otherwise. Neither the source token nor any request header is
    ever included.
    """

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        """HTTP status returned by ITOC360."""

        self.message = message
        """Server-supplied explanation."""

        super().__init__(f"request failed with status {status_code}: {message}")

    @property
    def unauthorized(self) -> bool:
        """Whether the token was missing or not recognised.

        ITOC360 answers 401 when no token is presented and 404 when the token
        matches no source, so both count as credential failures. Telling that
        404 apart from a genuinely missing resource means reading the server's
        wording; should ITOC360 rephrase it, this stops recognising the case
        but :attr:`status_code` and :attr:`message` still describe what
        happened.
        """
        if self.status_code == 401:
            return True
        return self.status_code == 404 and self.message.strip().lower() == (
            "source not found"
        )

    @property
    def subscription_inactive(self) -> bool:
        """Whether the organization's ITOC360 subscription has lapsed.

        ITOC360 answers 402 in that case and drops the event.
        """
        return self.status_code == 402

    @property
    def retryable(self) -> bool:
        """Whether the request is worth sending again unchanged.

        Server-side failures, rate limiting and a timed-out request are; a
        rejected payload is not.
        """
        return self.status_code in (408, 429) or self.status_code >= 500

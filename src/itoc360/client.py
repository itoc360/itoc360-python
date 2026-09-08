"""The ITOC360 Events API client."""

from __future__ import annotations

import http
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ._version import __version__
from .alert import Alert
from .errors import APIError, MissingTokenError, TransportError

__all__ = ["DEFAULT_BASE_URL", "Client", "EventResponse"]

DEFAULT_BASE_URL = "https://api.itoc360.app"
"""ITOC360 API endpoint used unless ``base_url`` says otherwise."""

_EVENTS_PATH = "/functions/v1/events"

# Caps how much of an error response is read before the body is discarded, so
# a misbehaving proxy cannot stream an unbounded reply into an error message.
_MAX_ERROR_BODY = 8 * 1024


def _sdk_version() -> str:
    """Report the installed version of this package.

    Falls back to the version recorded in ``_version`` when the package
    metadata is unavailable, which is the case while working on an uninstalled
    checkout.
    """
    try:
        from importlib.metadata import PackageNotFoundError, version
    except ImportError:  # pragma: no cover - Python < 3.8
        return __version__
    try:
        return version("itoc360")
    except PackageNotFoundError:
        return __version__


def _parse_timestamp(value: Any) -> datetime | None:
    """Parse an RFC 3339 timestamp, tolerating both ``Z`` and an offset."""
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


@dataclass
class EventResponse:
    """The event ITOC360 recorded, returned on success."""

    id: str = ""
    """Identifier of the stored event."""

    tenant_id: str = ""
    """Organization the source belongs to."""

    provider_id: int | None = None
    """Provider the source is configured for."""

    source_id: str = ""
    """Source the token resolved to."""

    type: str = ""
    """``"ALERT"`` for a firing event and ``"RESOLVE"`` for a resolved one."""

    fingerprint: str = ""
    """Deduplication key ITOC360 derived from the payload."""

    payload: dict[str, Any] = field(default_factory=dict)
    """The body as ITOC360 stored it."""

    created_at: datetime | None = None
    """When the event was recorded, or ``None`` if it could not be parsed."""

    raw: dict[str, Any] = field(default_factory=dict)
    """The response exactly as ITOC360 sent it."""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EventResponse:
        """Build a response from the decoded JSON body."""
        payload = data.get("payload")
        return cls(
            id=str(data.get("id", "")),
            tenant_id=str(data.get("tenant_id", "")),
            provider_id=data.get("provider_id"),
            source_id=str(data.get("source_id", "")),
            type=str(data.get("type", "")),
            fingerprint=str(data.get("fingerprint", "")),
            payload=payload if isinstance(payload, dict) else {},
            created_at=_parse_timestamp(data.get("created_at")),
            raw=data,
        )


class Client:
    """Sends events to a single ITOC360 source.

    :param token: the source token, created alongside a source in the ITOC360
        web application. It identifies both the organization the events belong
        to and the payload format the endpoint expects. Read it from the
        environment or a secret store; never commit it.
    :param base_url: a different ITOC360 deployment, for self-hosted
        installations and for tests. A trailing slash is ignored.
    :param timeout: seconds to wait for each request.
    :param user_agent: replaces the default, which identifies this SDK and its
        version. Prefer appending to it over replacing it.
    :param opener: a :class:`urllib.request.OpenerDirector` to send through,
        which is where proxies, custom TLS and instrumentation belong.
    :raises MissingTokenError: if the token is empty.
    """

    def __init__(
        self,
        token: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        user_agent: str | None = None,
        opener: urllib.request.OpenerDirector | None = None,
    ) -> None:
        if not token or not token.strip():
            raise MissingTokenError("a source token is required")

        self._token = token
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._user_agent = user_agent or f"itoc360-python/{_sdk_version()}"
        self._opener = opener

    def send_alert(self, alert: Alert, *, now: datetime | None = None) -> EventResponse:
        """Send an alert to ITOC360.

        The alert is expanded into the Prometheus Alertmanager webhook payload,
        so the source must be configured for a provider that speaks it:
        prometheus, mimir, cortex, loki, signoz or grafana. For any other
        provider, build that vendor's payload and use :meth:`send_raw`.

        :param alert: the alert to raise or resolve.
        :param now: clock reading used for the timestamps the alert leaves
            unset; defaults to the current time.
        :raises ValidationError: if the alert is missing a fingerprint or a
            summary, in which case ITOC360 is never contacted.
        :raises APIError: if ITOC360 rejects the request.
        :raises TransportError: if the request never reached ITOC360.
        """
        alert.validate()
        return self.send_raw(alert.to_payload(now))

    def send_raw(self, payload: Any) -> EventResponse:
        """Send ``payload`` to ITOC360 as the event body, encoded as JSON.

        It applies no shape of its own, so it works with every provider ITOC360
        supports: pass the payload that provider documents. Use
        :meth:`send_alert` instead when the source speaks the Alertmanager
        format.

        :raises TypeError: if ``payload`` cannot be encoded as JSON, in which
            case ITOC360 is never contacted.
        :raises APIError: if ITOC360 rejects the request.
        :raises TransportError: if the request never reached ITOC360.
        """
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self._base_url + _EVENTS_PATH,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": self._user_agent,
            },
        )

        opener = self._opener.open if self._opener else urllib.request.urlopen
        try:
            with opener(request, timeout=self._timeout) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise _api_error(exc) from None
        except urllib.error.URLError as exc:
            # The reason carries the transport failure. The request URL holds
            # no credentials, because the token travels in a header.
            raise TransportError(f"could not reach ITOC360: {exc.reason}") from exc
        except TimeoutError as exc:
            raise TransportError("the request to ITOC360 timed out") from exc
        except json.JSONDecodeError as exc:
            raise TransportError(
                f"ITOC360 returned a body that is not JSON: {exc}"
            ) from exc

        if not isinstance(decoded, dict):
            raise TransportError("ITOC360 returned a body that is not an object")
        return EventResponse.from_dict(decoded)


def _api_error(exc: urllib.error.HTTPError) -> APIError:
    """Turn a rejected response into an :class:`APIError`.

    The server's own message is preferred when the body is the documented
    error object.
    """
    try:
        body = exc.read(_MAX_ERROR_BODY)
    except OSError:
        body = b""

    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        phrase = http.HTTPStatus(exc.code).phrase if _known(exc.code) else ""
        return APIError(exc.code, phrase or "no message returned")

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None

    if isinstance(parsed, dict):
        for key in ("error", "message"):
            value = parsed.get(key)
            if isinstance(value, str) and value:
                return APIError(exc.code, value)

    # Not the documented shape — a gateway or proxy replied. Keep a bounded,
    # single-line excerpt so the caller can tell what answered.
    excerpt = " ".join(text.split())
    if len(excerpt) > 200:
        excerpt = excerpt[:200] + "..."
    return APIError(exc.code, excerpt)


def _known(code: int) -> bool:
    """Whether ``code`` is a status :mod:`http` can name."""
    try:
        http.HTTPStatus(code)
    except ValueError:
        return False
    return True

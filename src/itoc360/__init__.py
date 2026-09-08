"""Python client for the ITOC360 Events API.

ITOC360 is an incident management and on-call platform. This package sends
events to an ITOC360 source, which then runs them through the tenant's
escalation policies, on-call schedules and notification channels.

Authentication
--------------

Every request is authenticated with a source token. A source is created in the
ITOC360 web application; each one carries its own token and is bound to a
single provider type. The token is sent as an RFC 6750 bearer token::

    import os
    import itoc360

    client = itoc360.Client(os.environ["ITOC360_TOKEN"])

Sending alerts
--------------

:meth:`~itoc360.Client.send_alert` takes a provider-independent
:class:`~itoc360.Alert` and expands it into the Prometheus Alertmanager webhook
payload. It works with any source whose provider speaks that format:
prometheus, mimir, cortex, loki, signoz and grafana::

    client.send_alert(itoc360.Alert(
        fingerprint="db-primary-disk-full",
        summary="Disk usage on db-primary is at 95%",
        severity=itoc360.Severity.CRITICAL,
        status=itoc360.Status.FIRING,
    ))

``fingerprint`` is the deduplication key. ITOC360 groups every event carrying
the same fingerprint into one alert, so send the same value for the firing and
the resolved event, and a different value for an unrelated alert.

Sending other payloads
----------------------

A source configured for a different provider — Datadog, Zabbix, Dynatrace and
so on — expects that vendor's own payload. :meth:`~itoc360.Client.send_raw`
sends any value that encodes to JSON, leaving the shape entirely to the
caller::

    client.send_raw({"alert_id": "42", "alert_transition": "Triggered"})
"""

from __future__ import annotations

from ._version import __version__
from .alert import Alert, Severity, Status
from .client import DEFAULT_BASE_URL, Client, EventResponse
from .errors import (
    APIError,
    ITOC360Error,
    MissingTokenError,
    TransportError,
    ValidationError,
)

__all__ = [
    "DEFAULT_BASE_URL",
    "APIError",
    "Alert",
    "Client",
    "EventResponse",
    "ITOC360Error",
    "MissingTokenError",
    "Severity",
    "Status",
    "TransportError",
    "ValidationError",
    "__version__",
]

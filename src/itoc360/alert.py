"""The provider-independent alert and its Alertmanager representation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from .errors import ValidationError

__all__ = ["Alert", "Severity", "Status"]

# Labels the sender in the payload ITOC360 stores. It is useful when tracing
# where an alert came from.
_DEFAULT_RECEIVER = "itoc360-python"


class Severity(str, Enum):
    """Urgency of an alert.

    ITOC360 maps it to the alert's priority: ``CRITICAL`` maps to CRITICAL,
    ``ERROR`` to HIGH, ``WARNING`` to MEDIUM and ``INFO`` to LOW. Any other
    value leaves the alert without a priority.
    """

    CRITICAL = "critical"
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class Status(str, Enum):
    """Whether an alert is starting or ending.

    ``FIRING`` opens or updates an alert and ``RESOLVED`` closes it. No other
    value is accepted by ITOC360.
    """

    FIRING = "firing"
    RESOLVED = "resolved"


def _rfc3339(value: datetime) -> str:
    """Render a datetime as RFC 3339 in UTC.

    A naive datetime is read as UTC, which is what a caller reaching for
    ``datetime.utcnow()`` means.
    """
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Alert:
    """A single alert to send to ITOC360.

    :attr:`fingerprint` and :attr:`summary` are required. :attr:`status`
    defaults to :attr:`Status.FIRING`, :attr:`severity` to
    :attr:`Severity.WARNING` and :attr:`starts_at` to the time of sending.
    """

    fingerprint: str
    """Identifies the alert across its lifetime. Required.

    ITOC360 deduplicates on this value: an event whose fingerprint matches an
    open alert updates that alert instead of raising a new one. Derive it from
    what makes the condition unique — the host, the check and the object it
    watches, say — and keep it stable between the firing and the resolved
    event.
    """

    summary: str
    """One-line description shown as the alert's title in ITOC360 and in the
    notifications it sends. Required."""

    description: str = ""
    """Optional longer text shown alongside the summary."""

    severity: Severity = Severity.WARNING
    """Sets the alert's priority."""

    status: Status = Status.FIRING
    """Whether the alert is firing or resolved."""

    labels: dict[str, str] = field(default_factory=dict)
    """Arbitrary key-value pairs describing the alert, such as the instance or
    the service it concerns. Escalation rules can match on them.

    A ``severity`` key is added from :attr:`severity`; an explicit entry here
    does not override it.
    """

    annotations: dict[str, str] = field(default_factory=dict)
    """Additional key-value pairs carried with the alert. ``summary`` and
    ``description`` are filled in from the fields above."""

    starts_at: datetime | None = None
    """When the condition began. Defaults to the time of sending."""

    ends_at: datetime | None = None
    """When the condition cleared. Sent only for resolved alerts, where it
    defaults to the time of sending."""

    generator_url: str = ""
    """Optional link back to whatever raised the alert — a dashboard, a run, a
    log query."""

    receiver: str = ""
    """Names the sender in the stored payload. Defaults to
    ``"itoc360-python"``."""

    def validate(self) -> None:
        """Check that the alert can be sent.

        :meth:`~itoc360.Client.send_alert` calls this before every request, so
        calling it directly is only useful to report a problem earlier.

        :raises ValidationError: if a required field is missing or the status
            is not one ITOC360 accepts.
        """
        if not self.fingerprint:
            raise ValidationError(
                "fingerprint",
                "required: ITOC360 deduplicates alerts on this value, and "
                "events sent without one collapse into a single alert",
            )
        if not self.summary:
            raise ValidationError(
                "summary",
                "required: it is the alert title shown in ITOC360 and in notifications",
            )
        if self.status not in (Status.FIRING, Status.RESOLVED):
            raise ValidationError(
                "status",
                f'{self.status}: must be either "firing" or "resolved"',
            )

    def to_payload(self, now: datetime | None = None) -> dict[str, Any]:
        """Expand the alert into the Alertmanager body ITOC360 reads.

        :param now: clock reading used for the timestamps left unset; defaults
            to the current time.
        """
        if now is None:
            now = datetime.now(timezone.utc)

        status = Status(self.status).value
        receiver = self.receiver or _DEFAULT_RECEIVER

        labels = dict(self.labels)
        # ITOC360 reads the priority from alerts[0].labels.severity, so the
        # field wins over any entry the caller put in labels.
        labels["severity"] = Severity(self.severity).value

        annotations = dict(self.annotations)
        # ITOC360 renders the alert title from commonAnnotations.summary.
        annotations["summary"] = self.summary
        if self.description:
            annotations["description"] = self.description

        entry: dict[str, Any] = {
            "status": status,
            "labels": labels,
            "annotations": annotations,
            "startsAt": _rfc3339(self.starts_at or now),
            "fingerprint": self.fingerprint,
        }
        if self.generator_url:
            entry["generatorURL"] = self.generator_url

        if status == Status.RESOLVED.value:
            entry["endsAt"] = _rfc3339(self.ends_at or now)
        elif self.ends_at is not None:
            entry["endsAt"] = _rfc3339(self.ends_at)

        return {
            "receiver": receiver,
            "status": status,
            "alerts": [entry],
            "groupLabels": {"fingerprint": self.fingerprint},
            "commonLabels": labels,
            "commonAnnotations": annotations,
            "version": "4",
            "groupKey": self.fingerprint,
        }

"""Tests for the alert and its Alertmanager representation."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import itoc360

# The clock reading used wherever a test needs the defaults to be predictable.
FIXED_NOW = datetime(2026, 9, 7, 11, 4, 22, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("alert", "field"),
    [
        (itoc360.Alert(fingerprint="fp", summary="s"), None),
        (
            itoc360.Alert(
                fingerprint="fp", summary="s", status=itoc360.Status.RESOLVED
            ),
            None,
        ),
        (itoc360.Alert(fingerprint="", summary="s"), "fingerprint"),
        (itoc360.Alert(fingerprint="fp", summary=""), "summary"),
        # ITOC360 answers 500 rather than 400 for an unknown status, so the
        # SDK rejects it before the request goes out.
        (
            itoc360.Alert(
                fingerprint="fp",
                summary="s",
                status="acknowledged",  # type: ignore[arg-type]
            ),
            "status",
        ),
    ],
)
def test_validate(alert: itoc360.Alert, field: str | None) -> None:
    if field is None:
        alert.validate()
        return

    with pytest.raises(itoc360.ValidationError) as caught:
        alert.validate()
    assert caught.value.field == field


def test_payload_defaults() -> None:
    payload = itoc360.Alert(fingerprint="fp", summary="Disk full").to_payload(FIXED_NOW)

    assert payload["status"] == "firing"
    assert payload["receiver"] == "itoc360-python"
    assert len(payload["alerts"]) == 1

    entry = payload["alerts"][0]
    assert entry["labels"]["severity"] == "warning"
    assert entry["startsAt"] == "2026-09-07T11:04:22Z"
    assert "endsAt" not in entry


def test_payload_carries_the_fields_itoc360_reads() -> None:
    alert = itoc360.Alert(
        fingerprint="db-primary-disk-full",
        summary="Disk usage on db-primary is at 95%",
        description="The data volume has less than 5% free space left.",
        severity=itoc360.Severity.CRITICAL,
        labels={"instance": "db-01"},
    )
    payload = alert.to_payload(FIXED_NOW)
    entry = payload["alerts"][0]

    # ITOC360 deduplicates on alerts[0].fingerprint.
    assert entry["fingerprint"] == alert.fingerprint
    # It reads the priority from alerts[0].labels.severity.
    assert entry["labels"]["severity"] == "critical"
    # It renders the alert title from commonAnnotations.summary.
    assert payload["commonAnnotations"]["summary"] == alert.summary
    assert payload["commonAnnotations"]["description"] == alert.description
    assert entry["labels"]["instance"] == "db-01"


def test_severity_field_overrides_a_severity_label() -> None:
    payload = itoc360.Alert(
        fingerprint="fp",
        summary="s",
        severity=itoc360.Severity.CRITICAL,
        labels={"severity": "info"},
    ).to_payload(FIXED_NOW)

    assert payload["alerts"][0]["labels"]["severity"] == "critical"


def test_payload_does_not_mutate_the_alert() -> None:
    labels = {"instance": "db-01"}
    annotations = {"runbook": "https://example.test/runbook"}
    alert = itoc360.Alert(
        fingerprint="fp",
        summary="s",
        labels=labels,
        annotations=annotations,
    )

    alert.to_payload(FIXED_NOW)

    assert labels == {"instance": "db-01"}
    assert annotations == {"runbook": "https://example.test/runbook"}


def test_resolved_alert_sets_ends_at() -> None:
    payload = itoc360.Alert(
        fingerprint="fp", summary="s", status=itoc360.Status.RESOLVED
    ).to_payload(FIXED_NOW)

    assert payload["status"] == "resolved"
    assert payload["alerts"][0]["endsAt"] == "2026-09-07T11:04:22Z"


def test_timestamps_are_converted_to_utc() -> None:
    istanbul = timezone(timedelta(hours=3))
    payload = itoc360.Alert(
        fingerprint="fp",
        summary="s",
        status=itoc360.Status.RESOLVED,
        starts_at=datetime(2026, 9, 7, 14, 4, 22, tzinfo=istanbul),
        ends_at=datetime(2026, 9, 7, 14, 9, 22, tzinfo=istanbul),
    ).to_payload(FIXED_NOW)

    entry = payload["alerts"][0]
    assert entry["startsAt"] == "2026-09-07T11:04:22Z"
    assert entry["endsAt"] == "2026-09-07T11:09:22Z"


def test_naive_timestamps_are_read_as_utc() -> None:
    payload = itoc360.Alert(
        fingerprint="fp",
        summary="s",
        starts_at=datetime(2026, 9, 7, 11, 4, 22),
    ).to_payload(FIXED_NOW)

    assert payload["alerts"][0]["startsAt"] == "2026-09-07T11:04:22Z"


def test_generator_url_is_omitted_when_unset() -> None:
    payload = itoc360.Alert(fingerprint="fp", summary="s").to_payload(FIXED_NOW)
    assert "generatorURL" not in payload["alerts"][0]

    payload = itoc360.Alert(
        fingerprint="fp", summary="s", generator_url="https://example.test/run/1"
    ).to_payload(FIXED_NOW)
    assert payload["alerts"][0]["generatorURL"] == "https://example.test/run/1"


def test_payload_matches_the_provider_schema() -> None:
    # The prometheus provider's JSON Schema requires receiver, status and
    # alerts; everything else is optional.
    payload = json.loads(
        json.dumps(itoc360.Alert(fingerprint="fp", summary="s").to_payload(FIXED_NOW))
    )

    for name in ("receiver", "status", "alerts"):
        assert name in payload
    assert isinstance(payload["alerts"], list)


def test_enums_compare_as_strings() -> None:
    # Severity and Status subclass str, so callers can pass plain strings.
    assert itoc360.Severity.CRITICAL == "critical"
    assert itoc360.Status.FIRING == "firing"

    payload = itoc360.Alert(
        fingerprint="fp",
        summary="s",
        severity="error",  # type: ignore[arg-type]
        status="resolved",  # type: ignore[arg-type]
    ).to_payload(FIXED_NOW)

    assert payload["status"] == "resolved"
    assert payload["alerts"][0]["labels"]["severity"] == "error"

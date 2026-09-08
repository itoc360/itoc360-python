"""Tests for the ITOC360 client."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

import pytest

import itoc360
from conftest import SUCCESS_BODY, TEST_TOKEN, FakeEventsAPI


def sample_alert() -> itoc360.Alert:
    """A valid alert, for tests where the alert is not the subject."""
    return itoc360.Alert(
        fingerprint="db-primary-disk-full",
        summary="Disk usage on db-primary is at 95%",
        severity=itoc360.Severity.CRITICAL,
        status=itoc360.Status.FIRING,
    )


def client_for(server: FakeEventsAPI, **kwargs: Any) -> itoc360.Client:
    return itoc360.Client(TEST_TOKEN, base_url=server.url, **kwargs)


@pytest.mark.parametrize("token", ["", "   "])
def test_client_rejects_empty_token(token: str) -> None:
    with pytest.raises(itoc360.MissingTokenError):
        itoc360.Client(token)


def test_missing_token_is_also_a_value_error() -> None:
    # Code that guards constructor arguments generically should still catch it.
    with pytest.raises(ValueError):
        itoc360.Client("")


def test_client_defaults() -> None:
    client = itoc360.Client(TEST_TOKEN)
    assert client._base_url == itoc360.DEFAULT_BASE_URL
    assert client._timeout == 30.0
    # The version is read from the package metadata, so only the product token
    # is fixed.
    assert client._user_agent.startswith("itoc360-python/")
    assert client._user_agent != "itoc360-python/"


def test_base_url_trailing_slash_is_ignored() -> None:
    client = itoc360.Client(TEST_TOKEN, base_url="https://example.test/")
    assert client._base_url == "https://example.test"


def test_send_alert_request_shape(server: FakeEventsAPI) -> None:
    response = client_for(server).send_alert(sample_alert())

    assert len(server.requests) == 1
    recorded = server.requests[0]

    assert recorded.method == "POST"
    assert recorded.path == "/functions/v1/events"
    assert recorded.headers["authorization"] == f"Bearer {TEST_TOKEN}"
    assert recorded.headers["content-type"] == "application/json"
    assert recorded.headers["user-agent"].startswith("itoc360-python/")

    # The token must never travel in the URL.
    assert recorded.query == ""
    assert TEST_TOKEN not in recorded.path

    body = recorded.json
    assert body["status"] == "firing"
    assert len(body["alerts"]) == 1
    assert body["alerts"][0]["fingerprint"] == "db-primary-disk-full"

    assert response.type == "ALERT"
    assert response.id == SUCCESS_BODY["id"]
    assert response.provider_id == 21
    assert response.created_at is not None
    assert response.created_at.year == 2026
    assert response.raw == SUCCESS_BODY


def test_send_raw_sends_the_payload_verbatim(server: FakeEventsAPI) -> None:
    # A Datadog-shaped payload, to show send_raw imposes no format of its own.
    payload = {
        "alert_id": "42",
        "alert_transition": "Triggered",
        "alert_title": "CPU high",
        "alert_type": "error",
    }
    client_for(server).send_raw(payload)

    body = server.requests[0].json
    assert body == payload
    assert "alerts" not in body


def test_send_raw_rejects_an_unencodable_payload(server: FakeEventsAPI) -> None:
    with pytest.raises(TypeError):
        client_for(server).send_raw(object())
    assert server.requests == []


def test_custom_user_agent(server: FakeEventsAPI) -> None:
    client_for(server, user_agent="acme-pager/2.1").send_alert(sample_alert())
    assert server.requests[0].headers["user-agent"] == "acme-pager/2.1"


def test_custom_opener_is_used(server: FakeEventsAPI) -> None:
    calls: list[str] = []

    class _Recorder(urllib.request.BaseHandler):
        def http_request(
            self, request: urllib.request.Request
        ) -> urllib.request.Request:
            calls.append(request.full_url)
            return request

    opener = urllib.request.build_opener(_Recorder())
    client_for(server, opener=opener).send_alert(sample_alert())

    assert len(calls) == 1
    assert calls[0].endswith("/functions/v1/events")


def test_timeout_is_passed_through(server: FakeEventsAPI) -> None:
    seen: list[Any] = []

    class _Opener(urllib.request.OpenerDirector):
        def open(self, fullurl: Any, data: Any = None, timeout: Any = None) -> Any:
            seen.append(timeout)
            return urllib.request.urlopen(fullurl, timeout=timeout)

    client_for(server, timeout=7.5, opener=_Opener()).send_alert(sample_alert())
    assert seen == [7.5]


@pytest.mark.parametrize(
    ("status", "body", "message", "unauthorized", "subscription", "retryable"),
    [
        (400, {"error": "Invalid payload"}, "Invalid payload", False, False, False),
        (401, {"error": "Unauthorized"}, "Unauthorized", True, False, False),
        (404, {"error": "Source not found"}, "Source not found", True, False, False),
        # The wording is matched loosely.
        (404, {"error": "source not found"}, "source not found", True, False, False),
        # A 404 naming anything else is not a credential failure.
        (404, {"error": "Tenant not found"}, "Tenant not found", False, False, False),
        (
            402,
            {"error": "Tenant subscription is not active"},
            "Tenant subscription is not active",
            False,
            True,
            False,
        ),
        (408, {"error": "Request Timeout"}, "Request Timeout", False, False, True),
        (429, {"error": "Too Many Requests"}, "Too Many Requests", False, False, True),
        (
            500,
            {"error": "Internal Server Error"},
            "Internal Server Error",
            False,
            False,
            True,
        ),
    ],
)
def test_api_errors(
    server: FakeEventsAPI,
    status: int,
    body: dict[str, str],
    message: str,
    unauthorized: bool,
    subscription: bool,
    retryable: bool,
) -> None:
    server.status = status
    server.body = body

    with pytest.raises(itoc360.APIError) as caught:
        client_for(server).send_alert(sample_alert())

    error = caught.value
    assert error.status_code == status
    assert error.message == message
    assert error.unauthorized is unauthorized
    assert error.subscription_inactive is subscription
    assert error.retryable is retryable
    assert TEST_TOKEN not in str(error)


def test_api_error_from_a_non_json_gateway_reply(server: FakeEventsAPI) -> None:
    server.status = 502
    server.body = b"<html>\n  <body>bad gateway</body>\n</html>"

    with pytest.raises(itoc360.APIError) as caught:
        client_for(server).send_alert(sample_alert())

    assert caught.value.message == "<html> <body>bad gateway</body> </html>"
    assert caught.value.retryable is True


def test_api_error_from_an_empty_body(server: FakeEventsAPI) -> None:
    server.status = 403
    server.body = b""

    with pytest.raises(itoc360.APIError) as caught:
        client_for(server).send_alert(sample_alert())

    assert caught.value.message == "Forbidden"


def test_api_error_excerpt_is_bounded(server: FakeEventsAPI) -> None:
    server.status = 502
    server.body = b"x" * 5000

    with pytest.raises(itoc360.APIError) as caught:
        client_for(server).send_alert(sample_alert())

    assert len(caught.value.message) == 203  # 200 characters plus the ellipsis
    assert caught.value.message.endswith("...")


def test_unreachable_server_raises_transport_error(
    server: FakeEventsAPI,
) -> None:
    url = server.url
    server.shutdown()
    server.server_close()

    client = itoc360.Client(TEST_TOKEN, base_url=url, timeout=2.0)
    with pytest.raises(itoc360.TransportError) as caught:
        client.send_alert(sample_alert())
    assert TEST_TOKEN not in str(caught.value)


def test_malformed_success_body_raises_transport_error(
    server: FakeEventsAPI,
) -> None:
    server.body = b"{not json"

    with pytest.raises(itoc360.TransportError) as caught:
        client_for(server).send_alert(sample_alert())
    assert TEST_TOKEN not in str(caught.value)


def test_non_object_success_body_raises_transport_error(
    server: FakeEventsAPI,
) -> None:
    server.body = json.dumps([1, 2, 3]).encode("utf-8")

    with pytest.raises(itoc360.TransportError):
        client_for(server).send_alert(sample_alert())


def test_errors_never_carry_the_token(server: FakeEventsAPI) -> None:
    server.status = 401
    server.body = {"error": "Unauthorized"}

    with pytest.raises(itoc360.APIError) as caught:
        client_for(server).send_alert(sample_alert())

    assert TEST_TOKEN not in repr(caught.value)
    assert TEST_TOKEN not in str(caught.value)


def test_event_response_tolerates_a_missing_or_odd_body(
    server: FakeEventsAPI,
) -> None:
    server.body = {"id": "abc", "created_at": "not a timestamp"}

    response = client_for(server).send_alert(sample_alert())

    assert response.id == "abc"
    assert response.created_at is None
    assert response.type == ""
    assert response.payload == {}


def test_created_at_accepts_a_z_suffix(server: FakeEventsAPI) -> None:
    server.body = dict(SUCCESS_BODY, created_at="2026-09-07T11:04:22Z")

    response = client_for(server).send_alert(sample_alert())

    assert response.created_at is not None
    assert response.created_at.tzinfo is not None
    assert response.created_at.hour == 11


def test_http_error_is_not_chained_to_urllib(server: FakeEventsAPI) -> None:
    # The urllib exception is fully translated, so it should not resurface in
    # the traceback of the error the caller sees.
    server.status = 400
    server.body = {"error": "Invalid payload"}

    with pytest.raises(itoc360.APIError) as caught:
        client_for(server).send_alert(sample_alert())

    assert not isinstance(caught.value.__cause__, urllib.error.HTTPError)

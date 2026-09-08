"""Send one alert to ITOC360 and then resolve it.

Reads the source token from the ITOC360_TOKEN environment variable::

    export ITOC360_TOKEN=...
    python examples/basic.py
"""

from __future__ import annotations

import os
import sys

import itoc360

# The fingerprint ties the two events below to the same alert, so keep it
# derived from the condition rather than generated per run.
FINGERPRINT = "example-service-disk-usage"


def main() -> int:
    token = os.environ.get("ITOC360_TOKEN")
    if not token:
        print("set ITOC360_TOKEN to the token of an ITOC360 source", file=sys.stderr)
        return 1

    client = itoc360.Client(token)

    try:
        firing = client.send_alert(
            itoc360.Alert(
                fingerprint=FINGERPRINT,
                summary="Disk usage on example-service is at 95%",
                description="The data volume has less than 5% free space left.",
                severity=itoc360.Severity.CRITICAL,
                status=itoc360.Status.FIRING,
                labels={"instance": "example-01", "service": "example-service"},
            )
        )
        print(f"raised alert: id={firing.id} type={firing.type}")

        resolved = client.send_alert(
            itoc360.Alert(
                fingerprint=FINGERPRINT,
                summary="Disk usage on example-service is back to normal",
                severity=itoc360.Severity.CRITICAL,
                status=itoc360.Status.RESOLVED,
            )
        )
        print(f"resolved alert: id={resolved.id} type={resolved.type}")
    except itoc360.APIError as error:
        if error.unauthorized:
            print("ITOC360_TOKEN is not a valid source token", file=sys.stderr)
        elif error.subscription_inactive:
            print(
                "the ITOC360 subscription for this organization is not active",
                file=sys.stderr,
            )
        else:
            print(f"ITOC360 rejected the alert: {error}", file=sys.stderr)
        return 1
    except itoc360.TransportError as error:
        print(f"could not reach ITOC360: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

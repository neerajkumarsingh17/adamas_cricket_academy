"""MSG91 provider-managed OTP (OTP_SMS_BACKEND="msg91").

MSG91 generates, delivers and verifies the code itself — we never see it:

    POST /api/v5/otp         send   (MSG91 generates + SMSes the code)
    GET  /api/v5/otp/verify  verify (MSG91 checks the code the user typed)

Uses the stdlib HTTP client on purpose — two JSON calls don't justify a
new third-party dependency.
"""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)

BASE_URL = "https://control.msg91.com/api/v5/otp"
TIMEOUT_SECONDS = 10


class OTPProviderUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Could not reach the SMS service. Please try again in a moment."
    default_code = "otp_provider_unavailable"


def _msg91_mobile(mobile: str) -> str:
    """E.164 "+919876543210" -> MSG91's "919876543210"."""
    return mobile.lstrip("+")


def _call(method: str, path: str, params: dict, body: dict | None = None) -> dict:
    url = f"{BASE_URL}{path}?{urllib.parse.urlencode(params)}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"authkey": settings.MSG91_API_KEY, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = response.read()
    except urllib.error.HTTPError as exc:
        # MSG91 reports most failures as {"type": "error"} in the body;
        # a 4xx/5xx with a JSON body is handled the same way.
        payload = exc.read()
    except OSError as exc:
        # URLError, timeouts, connection reset/refused, TLS failures — all
        # OSError subclasses. A 503 the user can retry, never a 500.
        logger.error("MSG91 %s %s unreachable: %s", method, path or "/", exc)
        raise OTPProviderUnavailable() from exc

    try:
        result = json.loads(payload or b"{}")
    except ValueError as exc:
        logger.error("MSG91 %s %s returned non-JSON: %r", method, path or "/", payload[:200])
        raise OTPProviderUnavailable() from exc
    return result if isinstance(result, dict) else {}


def send_otp(mobile: str, *, otp_length: int, expiry_minutes: int) -> None:
    """MSG91 Send OTP API. Raises OTPProviderUnavailable if MSG91 doesn't
    accept the request — the user must not be told an OTP was sent when
    it wasn't.
    """
    result = _call(
        "POST",
        "",
        {
            "mobile": _msg91_mobile(mobile),
            "template_id": settings.MSG91_TEMPLATE_ID,
            "otp_length": otp_length,
            "otp_expiry": expiry_minutes,
        },
        # VAR2 is the DLT template's "valid for ## minutes" variable.
        body={"VAR2": str(expiry_minutes)},
    )
    if result.get("type") != "success":
        logger.error("MSG91 send OTP failed for %s: %s", mobile, result.get("message"))
        raise OTPProviderUnavailable()


def verify_otp(mobile: str, otp: str) -> bool:
    """MSG91 Verify OTP API. A wrong, expired or already-used code is a
    plain False (-> 401); only an unreachable provider raises.
    """
    result = _call("GET", "/verify", {"mobile": _msg91_mobile(mobile), "otp": otp})
    if result.get("type") == "success":
        return True
    logger.info("MSG91 OTP verify rejected for %s: %s", mobile, result.get("message"))
    return False

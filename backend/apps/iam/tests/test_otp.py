from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.iam.services import generate_and_store_otp, verify_otp
from apps.people.tests.factories import PersonFactory

from .factories import UserFactory


@pytest.fixture
def api_client():
    return APIClient()


@pytest.mark.django_db
def test_otp_login_works_end_to_end_against_stubbed_sms_backend(api_client):
    person = PersonFactory(mobile="9876543210")
    UserFactory(person=person)

    with patch("apps.iam.services.send_otp_sms") as mock_send:
        request_response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})
    assert request_response.status_code == 200

    mock_send.assert_called_once()
    sent_mobile, otp = mock_send.call_args[0]
    assert sent_mobile == "+919876543210"
    assert len(otp) == 6

    verify_response = api_client.post(
        "/api/v1/auth/otp/verify/", {"mobile": "9876543210", "otp": otp}
    )

    assert verify_response.status_code == 200
    assert "access" in verify_response.data
    assert "refresh" in verify_response.data


@pytest.mark.django_db
def test_otp_verify_rejects_wrong_code(api_client):
    person = PersonFactory(mobile="9876543210")
    UserFactory(person=person)

    with patch("apps.iam.services.send_otp_sms"):
        api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    response = api_client.post(
        "/api/v1/auth/otp/verify/", {"mobile": "9876543210", "otp": "000000"}
    )

    assert response.status_code == 401


def test_otp_is_single_use():
    otp = generate_and_store_otp("+919876543210")

    assert verify_otp("+919876543210", otp) is True
    assert verify_otp("+919876543210", otp) is False


@pytest.mark.django_db
def test_unregistered_number_is_told_to_register_through_the_academy(api_client):
    from apps.core.tests.factories import BranchFactory

    BranchFactory(contact_number="+919000012345", is_active=True)
    PersonFactory(mobile="9876543210")  # no User account linked

    with patch("apps.iam.services.send_otp_sms") as mock_send:
        response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    assert response.status_code == 404
    assert response.data["code"] == "mobile_not_registered"
    assert "register through the academy" in response.data["message"]
    assert "+919000012345" in response.data["message"]
    mock_send.assert_not_called()


@pytest.mark.django_db
def test_without_a_branch_contact_the_setting_is_shown(api_client, settings):
    settings.ACADEMY_CONTACT_NUMBER = "033-1234-5678"

    response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    assert response.status_code == 404
    assert "033-1234-5678" in response.data["message"]


@pytest.mark.django_db
def test_number_without_a_login_is_still_rate_limited(api_client):
    for _ in range(3):
        api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    assert response.status_code == 429


@pytest.mark.django_db
def test_fourth_otp_request_in_ten_minutes_is_throttled(api_client):
    person = PersonFactory(mobile="9876543210")
    UserFactory(person=person)

    with patch("apps.iam.services.send_otp_sms"):
        for _ in range(3):
            response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})
            assert response.status_code == 200

        fourth_response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    assert fourth_response.status_code == 429


@pytest.mark.django_db
def test_otp_rate_limit_is_keyed_by_normalised_mobile(api_client):
    """ "9876543210" and "+91-98765-43210" are the same number — the limit
    must be shared, not bypassable by varying the input format.
    """
    person = PersonFactory(mobile="9876543210")
    UserFactory(person=person)

    with patch("apps.iam.services.send_otp_sms"):
        api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})
        api_client.post("/api/v1/auth/otp/request/", {"mobile": "+91-98765-43210"})
        api_client.post("/api/v1/auth/otp/request/", {"mobile": "09876543210"})

        fourth_response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "919876543210"})

    assert fourth_response.status_code == 429


# ── MSG91 provider-managed OTP (OTP_SMS_BACKEND="msg91") ──────────────────
# MSG91 HTTP is mocked at apps.iam.msg91._call — tests never hit the network.


@pytest.fixture
def msg91_settings(settings):
    settings.OTP_SMS_BACKEND = "msg91"
    settings.MSG91_API_KEY = "test-key"
    settings.MSG91_TEMPLATE_ID = "test-template"
    settings.MSG91_OTP_EXPIRY_MINUTES = 5
    settings.OTP_TEST_NUMBERS = ""
    return settings


@pytest.mark.django_db
def test_msg91_send_and_verify_end_to_end(api_client, msg91_settings):
    person = PersonFactory(mobile="9876543210")
    UserFactory(person=person)

    with patch("apps.iam.msg91._call", return_value={"type": "success"}) as mock_call:
        request_response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})
        assert request_response.status_code == 200
        assert request_response.data["expires_in"] == 300

        method, path, params = mock_call.call_args[0]
        assert (method, path) == ("POST", "")
        assert params == {
            "mobile": "919876543210",
            "template_id": "test-template",
            "otp_length": 6,
            "otp_expiry": 5,
        }
        assert mock_call.call_args.kwargs["body"] == {"VAR2": "5"}

        verify_response = api_client.post(
            "/api/v1/auth/otp/verify/", {"mobile": "9876543210", "otp": "123456"}
        )
        assert mock_call.call_args[0] == (
            "GET",
            "/verify",
            {"mobile": "919876543210", "otp": "123456"},
        )

    assert verify_response.status_code == 200
    assert "access" in verify_response.data


@pytest.mark.django_db
def test_msg91_rejected_code_is_401(api_client, msg91_settings):
    person = PersonFactory(mobile="9876543210")
    UserFactory(person=person)

    with patch("apps.iam.msg91._call", return_value={"type": "error", "message": "OTP not match"}):
        response = api_client.post(
            "/api/v1/auth/otp/verify/", {"mobile": "9876543210", "otp": "000000"}
        )

    assert response.status_code == 401


@pytest.mark.django_db
def test_msg91_send_failure_is_503_not_success(api_client, msg91_settings):
    UserFactory(person=PersonFactory(mobile="9876543210"))
    with patch(
        "apps.iam.msg91._call", return_value={"type": "error", "message": "Invalid authkey"}
    ):
        response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    assert response.status_code == 503
    assert response.data["code"] == "otp_provider_unavailable"


@pytest.mark.django_db
def test_msg91_unreachable_is_503(api_client, msg91_settings):
    UserFactory(person=PersonFactory(mobile="9876543210"))
    import urllib.error

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
        response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    assert response.status_code == 503


@pytest.mark.django_db
def test_msg91_requests_are_still_rate_limited(api_client, msg91_settings):
    UserFactory(person=PersonFactory(mobile="9876543210"))
    with patch("apps.iam.msg91._call", return_value={"type": "success"}) as mock_call:
        for _ in range(3):
            assert (
                api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"}).status_code
                == 200
            )
        fourth = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    assert fourth.status_code == 429
    assert mock_call.call_count == 3  # throttled request never reaches MSG91


@pytest.mark.django_db
def test_msg91_test_numbers_bypass_provider(api_client, msg91_settings):
    msg91_settings.OTP_TEST_NUMBERS = "9876543210:111222"
    person = PersonFactory(mobile="9876543210")
    UserFactory(person=person)

    with patch("apps.iam.msg91._call") as mock_call:
        api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})
        response = api_client.post(
            "/api/v1/auth/otp/verify/", {"mobile": "9876543210", "otp": "111222"}
        )

    mock_call.assert_not_called()
    assert response.status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("bad", ["98765", "abcdefghij", "+", "98765432101234567"])
def test_an_invalid_mobile_is_a_400_not_a_500(api_client, bad):
    for url in ("/api/v1/auth/otp/request/", "/api/v1/auth/otp/verify/"):
        response = api_client.post(url, {"mobile": bad, "otp": "123456"})
        assert response.status_code == 400, (url, response.data)
        assert "mobile" in response.data["field_errors"]


@pytest.mark.django_db
def test_msg91_connection_reset_is_503(api_client, msg91_settings):
    UserFactory(person=PersonFactory(mobile="9876543210"))

    with patch("urllib.request.urlopen", side_effect=ConnectionResetError("reset")):
        response = api_client.post("/api/v1/auth/otp/request/", {"mobile": "9876543210"})

    assert response.status_code == 503

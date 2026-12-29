"""OTP generation/verification (docs/02-api-spec.md, Auth section).

OTP_SMS_BACKEND picks who owns the code:
  - "console" (default): generated here, hash kept in Redis, code logged.
  - "msg91": MSG91 generates, SMSes and verifies it (apps.iam.msg91).
Rate limiting is always enforced here, before any provider call.

Callers pass an already E.164-normalised mobile number.
"""

import hashlib
import logging
import secrets

import redis
from django.conf import settings
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, Throttled, ValidationError

from apps.people.services import (
    MOBILE_LOGIN_TAKEN_MESSAGE,
    normalize_mobile_e164,
)

from . import msg91

logger = logging.getLogger(__name__)

OTP_LENGTH = 6
OTP_TTL_SECONDS = 600  # 10 minutes
OTP_RATE_LIMIT = 3
OTP_RATE_WINDOW_SECONDS = 600  # 10 minutes


def _redis_client() -> redis.Redis:
    return redis.from_url(settings.REDIS_URL)


def _otp_key(mobile: str) -> str:
    return f"otp:code:{mobile}"


def _rate_key(mobile: str) -> str:
    return f"otp:rate:{mobile}"


def _hash_otp(otp: str) -> str:
    return hashlib.sha256(otp.encode()).hexdigest()


def _test_otp(mobile: str) -> str | None:
    """settings.OTP_TEST_NUMBERS ("mobile:code,mobile:code", .env-configured,
    blank by default): a fixed code for specific test numbers only — every
    other number still gets a random one, in every environment including
    staging/prod. `mobile` is already E.164-normalised (this module's own
    contract); test numbers are normalised the same way here so `.env` can
    list them in whatever raw form is convenient.
    """
    raw = getattr(settings, "OTP_TEST_NUMBERS", "") or ""
    for pair in raw.split(","):
        pair = pair.strip()
        if not pair or ":" not in pair:
            continue
        raw_mobile, _, code = pair.partition(":")
        try:
            if normalize_mobile_e164(raw_mobile.strip()) == mobile:
                return code.strip()
        except ValueError:
            continue
    return None


def otp_ttl_seconds() -> int:
    if settings.OTP_SMS_BACKEND == "msg91":
        return settings.MSG91_OTP_EXPIRY_MINUTES * 60
    return OTP_TTL_SECONDS


def _uses_msg91(mobile: str) -> bool:
    """OTP_SMS_BACKEND="msg91": MSG91 generates, sends and verifies the code.
    OTP_TEST_NUMBERS still use their fixed local code so demo/test logins
    keep working without a real handset.
    """
    return settings.OTP_SMS_BACKEND == "msg91" and _test_otp(mobile) is None


def _enforce_rate_limit(mobile: str) -> None:
    """OTP_RATE_LIMIT requests per OTP_RATE_WINDOW_SECONDS per mobile —
    raises rest_framework.exceptions.Throttled past that. Applied before
    any provider call, so it also caps SMS spend.
    """
    client = _redis_client()
    rate_key = _rate_key(mobile)
    count = client.incr(rate_key)
    if count == 1:
        client.expire(rate_key, OTP_RATE_WINDOW_SECONDS)
    if count > OTP_RATE_LIMIT:
        wait = client.ttl(rate_key)
        raise Throttled(wait=wait if wait and wait > 0 else OTP_RATE_WINDOW_SECONDS)


class MobileNotRegistered(APIException):
    """The number has no portal login: tell the user how to get one
    (academy rule) instead of pretending an OTP was sent."""

    status_code = status.HTTP_404_NOT_FOUND
    default_code = "mobile_not_registered"

    def __init__(self, contact_number: str = ""):
        message = "This mobile number is not registered. Please register through the academy"
        message += f" — contact {contact_number}." if contact_number else " office."
        super().__init__(detail=message)


def academy_contact_number() -> str:
    """Master data first: the default branch's contact number, else any
    active branch's; else settings.ACADEMY_CONTACT_NUMBER; else ""."""
    from apps.core.models import Branch

    number = (
        Branch.objects.filter(is_active=True)
        .exclude(contact_number="")
        .order_by("-is_default", "name")
        .values_list("contact_number", flat=True)
        .first()
    )
    return str(number or getattr(settings, "ACADEMY_CONTACT_NUMBER", "") or "")


def request_otp(mobile: str, *, send: bool = True) -> None:
    """POST /auth/otp/request: rate-limit, then either ask MSG91 to generate
    and send the code, or generate it locally and hand it to send_otp_sms.

    send=False (the number has no login): rate-limited exactly the same,
    then MobileNotRegistered (404) telling them to register through the
    academy — nothing is generated or sent, so no SMS spend on a number that
    can never verify, and no SMS-bombing of arbitrary numbers at our cost.
    """
    if not send:
        # Rate-limited first, so the "not registered" answer below can't be
        # used to check numbers in bulk.
        _enforce_rate_limit(mobile)
        logger.info(
            "OTP request for ******%s: no single active login on this number — no SMS sent.",
            mobile[-4:],
        )
        raise MobileNotRegistered(academy_contact_number())
    if _uses_msg91(mobile):
        _enforce_rate_limit(mobile)
        msg91.send_otp(
            mobile, otp_length=OTP_LENGTH, expiry_minutes=settings.MSG91_OTP_EXPIRY_MINUTES
        )
        return
    otp = generate_and_store_otp(mobile)
    send_otp_sms(mobile, otp)


def generate_and_store_otp(mobile: str) -> str:
    """Local (non-provider) code. Rate-limited via _enforce_rate_limit.

    Only the hash is stored, in Redis with a TTL, never the plaintext code
    and never in the database at all.
    """
    _enforce_rate_limit(mobile)
    client = _redis_client()

    # Two fixed-code overrides, checked before falling back to random:
    #  1. OTP_TEST_NUMBERS (base.py) — specific numbers only, every
    #     environment including staging/prod. Logged below since it's a
    #     deliberate exception on a real deployment.
    #  2. DEV_STATIC_OTP (dev.py only, unset in staging.py/prod.py) — every
    #     number, so testing several demo accounts locally doesn't mean
    #     fishing the real code out of the console log each time.
    # Either way the code is still stored and rate-limited exactly like a
    # random one — only where the code itself comes from changes.
    test_otp = _test_otp(mobile)
    if test_otp:
        logger.warning("TEST OTP override used for %s (fixed code, not random).", mobile)
    static_otp = getattr(settings, "DEV_STATIC_OTP", None)
    otp = test_otp or static_otp or f"{secrets.randbelow(10**OTP_LENGTH):0{OTP_LENGTH}d}"
    client.set(_otp_key(mobile), _hash_otp(otp), ex=OTP_TTL_SECONDS)
    return otp


def verify_otp(mobile: str, otp: str) -> bool:
    """One-time use: a verified (or exhausted) code can't be replayed.
    MSG91 enforces the same itself (a second verify is rejected).
    """
    if _uses_msg91(mobile):
        return msg91.verify_otp(mobile, otp)
    client = _redis_client()
    key = _otp_key(mobile)
    stored_hash = client.get(key)
    if stored_hash is None:
        return False
    stored_hash_str = stored_hash.decode() if isinstance(stored_hash, bytes) else stored_hash
    if stored_hash_str != _hash_otp(otp):
        return False
    client.delete(key)
    return True


def get_or_create_user_for_person(person, *, role_code: str) -> tuple:
    """Provisions the OTP login a Guardian or Student needs to use the
    existing role-agnostic `OTPVerifyView` (docs/02-api-spec.md's Auth
    section) — that view has no separate "signup" step, so something has
    to create the `User` row the first time someone is given portal
    access. Shared by the guardian-mapping flow (role="parent") and the
    student login-access action (role="student") so the provisioning rule
    — including the collision guard below — only lives in one place.

    Shared number between a parent and a student (family phone) — the
    **student owns the login** (academy rule): OTP on that number opens
    the student's profile, never the parent's.
      - role="student" while a parent-only login holds the number: that
        parent login is deactivated and the student's is created.
      - role="parent" while a student login holds the number: no parent
        login is created; returns `(None, False)`.
    Any other clash (e.g. two students) is still a 400.

    Returns `(user, created)`; `user` is None only in the skipped-parent case.
    """
    from .models import Role, User, UserRole

    user = User.objects.filter(person=person).first()
    created = False
    if user is None:
        # OTPVerifyView._find_user_by_mobile requires *exactly one* active
        # User per mobile number — two active logins on one number would
        # lock both people out.
        holders = list(
            User.objects.filter(person__mobile=person.mobile, is_active=True).exclude(
                person_id=person.pk
            )
        )
        if holders:
            holder_roles = {
                u.pk: set(u.user_roles.values_list("role__code", flat=True)) for u in holders
            }
            if role_code == "parent" and any("student" in roles for roles in holder_roles.values()):
                return None, False  # the student keeps the number
            if role_code == "student" and all(
                "parent" in roles and "student" not in roles for roles in holder_roles.values()
            ):
                _hand_number_to_student(holders)
            else:
                raise ValidationError({"mobile": MOBILE_LOGIN_TAKEN_MESSAGE})
        user = User.objects.create(login_id=person.mobile, person=person, is_active=True)
        user.set_unusable_password()
        user.save(update_fields=["password"])
        created = True

    role = Role.objects.get(code=role_code)
    UserRole.objects.get_or_create(
        user=user, role=role, defaults={"valid_from": timezone.localdate()}
    )
    return user, created


def _hand_number_to_student(parent_logins) -> None:
    """Deactivate parent-only logins on a number a student is taking over.
    Their login_id (the mobile, unique) is released so the student's login
    can use it; the row is kept (audit trail, reversible by an admin)."""
    from apps.people.models import Guardian

    for login in parent_logins:
        logger.warning(
            "Parent login %s deactivated: its mobile now belongs to a student login.", login.pk
        )
        login.is_active = False
        login.login_id = f"{login.login_id}~superseded~{str(login.pk)[:8]}"
        login.save(update_fields=["is_active", "login_id"])
        Guardian.objects.filter(person_id=login.person_id).update(portal_access=False)


def send_otp_sms(mobile: str, otp: str) -> None:
    """Delivery for locally generated codes (console backend and
    OTP_TEST_NUMBERS). With OTP_SMS_BACKEND="msg91", MSG91 delivers its own
    code and this isn't called for real numbers.
    """
    if settings.OTP_SMS_BACKEND == "msg91":
        logger.info("OTP for test number %s: %s (local code, not sent via MSG91)", mobile, otp)
        return
    if settings.NOTIFICATION_BACKEND == "console":
        logger.info("OTP for %s: %s (console backend — dev/test only)", mobile, otp)
        return
    # Misconfigured server (typically OTP_SMS_BACKEND missing from the
    # server's .env): a clear log line + 503, not an opaque 500.
    logger.error(
        "OTP not sent: OTP_SMS_BACKEND=%r and NOTIFICATION_BACKEND=%r — set "
        "OTP_SMS_BACKEND=msg91 (plus MSG91_API_KEY, MSG91_TEMPLATE_ID) in this server's .env.",
        settings.OTP_SMS_BACKEND,
        settings.NOTIFICATION_BACKEND,
    )
    raise msg91.OTPProviderUnavailable()

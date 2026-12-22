"""A student paying their own monthly fee online, from My payments.

Online only — the gateway's signed confirmation is the verification, so
nothing here ever records cash or a cheque. The amount is never taken from
the browser: it is the student's monthly fee from the branch fee chart
(monthly_fee_for), the same price the Payments desk pre-fills. Everything
after the checkout window (confirm, webhook, settle, invoice) is the
existing ledger flow in `online`.
"""

import datetime
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.core.models import PaymentType

from . import online
from .gateways import online_enabled
from .models import OnlinePayment, OnlinePaymentKind
from .services import is_current_month_paid


def monthly_fee_for(person) -> Decimal | None:
    """The person's monthly fee: the fee chart (core.FeeStructure) row for
    their seat at their branch; failing that, their active batch's own fee.
    None when they aren't an active student or nothing prices their seat.
    """
    from apps.academics.batch.models import BatchEnrollment
    from apps.admissions.admission.models import AdmissionIntake
    from apps.admissions.student.models import Student, StudentStatus
    from apps.core.services.fees import fee_structure_for

    student = (
        Student.objects.filter(person=person, status=StudentStatus.ACTIVE)
        .order_by("-admission_date")
        .first()
    )
    if student is None:
        return None

    intake = AdmissionIntake.objects.filter(admission_id=student.admission_id).first()
    if intake is not None:
        row = fee_structure_for(
            residential=student.residential,
            days_per_week=intake.days_per_week,
            student_origin=intake.student_origin,
            branch=intake.branch,
        )
        if row is not None:
            return row.monthly_fee

    enrollment = (
        BatchEnrollment.objects.filter(student=student, is_active=True)
        .select_related("batch")
        .first()
    )
    if enrollment is None:
        return None
    return (
        enrollment.batch.residential_monthly_fee
        if student.residential
        else enrollment.batch.monthly_fee
    )


def monthly_payment_type() -> PaymentType | None:
    """What a self-paid month is recorded as: the first active recurring
    payment type (master data — "Monthly Coaching Fee" as seeded)."""
    return (
        PaymentType.objects.filter(is_active=True, is_recurring=True)
        .order_by("display_order", "code")
        .first()
    )


def _current_period() -> datetime.date:
    return timezone.localdate().replace(day=1)


def quote(person) -> dict:
    """What My payments shows: can this person pay this month online now,
    how much, and if not, why not (a student-readable reason)."""
    period = _current_period()
    base = {
        "available": False,
        "reason": "",
        "billing_period": period,
        "amount": None,
        "payment_type_label": None,
        "gateway_label": None,
    }
    if person is None:
        return {**base, "reason": "There is no student record linked to this login."}
    if is_current_month_paid(person):
        return {**base, "reason": "This month is already paid."}

    gateway = online_enabled()
    payment_type = monthly_payment_type()
    amount = monthly_fee_for(person)
    if gateway is None:
        return {**base, "reason": "Online payment isn't available right now."}
    if payment_type is None or not amount:
        return {
            **base,
            "reason": "Your monthly fee isn't set up yet. Please contact the academy office.",
        }
    return {
        **base,
        "available": True,
        "amount": amount,
        "payment_type_label": payment_type.label,
        "gateway_label": gateway.label,
    }


def start(person, *, user) -> tuple[OnlinePayment, dict]:
    """Open a gateway checkout for this month's fee, at the quoted amount."""
    q = quote(person)
    if not q["available"]:
        raise ValidationError({"detail": q["reason"]}, code="cannot_pay_online")
    payment_type = monthly_payment_type()
    return online.start_ledger_checkout(
        person=person,
        payment_type=payment_type,
        billing_period=q["billing_period"],
        amount=q["amount"],
        user=user,
    )


def confirm(person, attempt_id, payload: dict) -> OnlinePayment:
    """The checkout window's success report — only for this person's own
    checkout. Someone else's attempt id is a 404, not a 403."""
    attempt = OnlinePayment.objects.filter(
        pk=attempt_id, person=person, kind=OnlinePaymentKind.CHECKOUT
    ).first()
    if attempt is None:
        raise NotFound()
    online.confirm(attempt, payload)
    attempt.refresh_from_db()
    return attempt

"""A student paying their own monthly fee online, from My payments.

Online only — the gateway's signed confirmation is the verification, so
nothing here ever records cash or a cheque. The amount is never taken from
the browser: it is the student's monthly fee from the branch fee chart
(monthly_fee_for), the same price the Payments desk pre-fills. Everything
after the checkout window (confirm, webhook, settle, invoice) is the
existing ledger flow in `online`.
"""

import datetime
import logging
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.core.models import PaymentType

from . import online
from .gateways import GatewayError, online_enabled
from .models import (
    OnlinePayment,
    OnlinePaymentKind,
    OnlinePaymentStatus,
    Payment,
    PaymentLedgerStatus,
)

logger = logging.getLogger(__name__)


class EarlierPaymentCompleted(APIException):
    """409: the previous checkout window actually took the money (the
    gateway says so), so its months are now recorded — no new window."""

    status_code = 409
    default_code = "earlier_payment_completed"
    default_detail = "Your earlier payment went through and is now recorded."


def _active_student(person):
    """The person's current (latest active) Student record, or None."""
    from apps.admissions.student.models import Student, StudentStatus

    return (
        Student.objects.filter(person=person, status=StudentStatus.ACTIVE)
        .order_by("-admission_date")
        .first()
    )


def first_billing_month(person) -> datetime.date | None:
    """The first month a student can be billed for: their admission month.
    Nothing before it — the student wasn't at the academy yet. None when
    the person isn't an active student (no rule to apply)."""
    student = _active_student(person) if person is not None else None
    if student is None or student.admission_date is None:
        return None
    return student.admission_date.replace(day=1)


def assert_not_before_admission(person, billing_period: datetime.date | None) -> None:
    """Refuse a monthly-fee month before the student's admission month —
    used by every way staff record or collect a month (desk, online
    checkout, payment link)."""
    first = first_billing_month(person)
    if billing_period and first and billing_period < first:
        raise ValidationError(
            {
                "billing_period": [
                    f"This student joined in {first:%B %Y} — choose {first:%B %Y} or a later month."
                ]
            },
            code="before_admission",
        )


def monthly_fee_for(person) -> Decimal | None:
    """The person's monthly fee: the fee chart (core.FeeStructure) row for
    their seat at their branch; failing that, their active batch's own fee.
    None when they aren't an active student or nothing prices their seat.
    """
    from apps.academics.batch.models import BatchEnrollment
    from apps.admissions.admission.models import AdmissionIntake
    from apps.core.services.fees import fee_structure_for

    student = _active_student(person)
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
    # One fee per batch — the batch's type already matches the student's.
    return enrollment.batch.monthly_fee


def monthly_payment_type() -> PaymentType | None:
    """What a self-paid month is recorded as: the first active recurring
    payment type (master data — "Monthly Coaching Fee" as seeded)."""
    return (
        PaymentType.objects.filter(is_active=True, is_recurring=True)
        .order_by("display_order", "code")
        .first()
    )


# How far ahead a student can pay: the current month plus this many
# upcoming months (12 → December plus January–December of next year).
ADVANCE_MONTHS = 12


def _add_months(month: datetime.date, n: int) -> datetime.date:
    total = month.year * 12 + month.month - 1 + n
    return datetime.date(total // 12, total % 12 + 1, 1)


def _months_between(first: datetime.date, last: datetime.date) -> list[datetime.date]:
    months, m = [], first
    while m <= last:
        months.append(m)
        m = _add_months(m, 1)
    return months


def _paid_months(person, months: list[datetime.date]) -> set[datetime.date]:
    """Months already covered by a confirmed/settled recurring payment —
    the same rule as "paid this month" (services.current_month_paid_payments)."""
    return {
        m
        for m in Payment.objects.filter(
            person=person,
            payment_type__is_recurring=True,
            billing_period__in=months,
            status__in=[PaymentLedgerStatus.CONFIRMED, PaymentLedgerStatus.SETTLED],
        ).values_list("billing_period", flat=True)
        if m is not None
    }


def month_rows(person) -> list[dict]:
    """Every month the student can see on the Pay online grid, oldest first:
    from the earliest unpaid month since their admission (arrears, shown
    as "overdue") — or this month, if nothing before it is unpaid — up to
    ADVANCE_MONTHS ahead. Each is "paid", "overdue" or "due"."""
    current = timezone.localdate().replace(day=1)
    last = _add_months(current, ADVANCE_MONTHS)
    student = _active_student(person)
    first = current
    if student is not None and student.admission_date:
        first = min(student.admission_date.replace(day=1), current)
    every = _months_between(first, last)
    paid = _paid_months(person, every)
    first_unpaid = next((m for m in every if m not in paid), None)
    shown_from = min(first_unpaid, current) if first_unpaid else current
    return [
        {
            "billing_period": m,
            "status": "paid" if m in paid else ("overdue" if m < current else "due"),
        }
        for m in every
        if m >= shown_from
    ]


def _settle_open_checkouts(person) -> list[OnlinePayment]:
    """Ask the gateway about this person's still-open monthly-fee
    checkouts and record any that were actually paid — e.g. the window was
    closed just as a UPI/net-banking payment went through, so the browser
    never reported it. Returns the attempts that turned out paid. Costs a
    gateway call only while an attempt is open (normally none)."""
    payment_type = monthly_payment_type()
    if person is None or payment_type is None:
        return []
    open_ids = list(
        online.open_attempts(
            OnlinePayment.objects.filter(person=person, payment_type=payment_type)
        ).values_list("pk", flat=True)
    )
    if not open_ids:
        return []
    online.sync_all(OnlinePayment.objects.filter(pk__in=open_ids))
    return list(OnlinePayment.objects.filter(pk__in=open_ids, status=OnlinePaymentStatus.PAID))


def quote(person, *, sync: bool = True) -> dict:
    """What My payments shows: the months the student can pay online now
    (arrears first, then this month and up to ADVANCE_MONTHS ahead) with
    each one's status, the monthly fee, and — when nothing can be paid — a
    student-readable reason. Months are paid strictly in order (start()).
    `sync` first records any open checkout the gateway says was paid, so
    the grid never offers a month that's already been charged."""
    if sync:
        try:
            _settle_open_checkouts(person)
        except GatewayError:
            # Gateway unreachable — show the grid anyway; start() re-checks.
            logger.warning("Could not sync open checkouts", exc_info=True)
    base = {
        "available": False,
        "reason": "",
        "monthly_amount": None,
        "payment_type_label": None,
        "gateway_label": None,
        "months": [],
    }
    if person is None:
        return {**base, "reason": "There is no student record linked to this login."}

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

    rows = month_rows(person)
    if all(r["status"] == "paid" for r in rows):
        return {
            **base,
            "reason": f"You've paid every month up to {rows[-1]['billing_period']:%B %Y}.",
            "months": rows,
        }
    return {
        **base,
        "available": True,
        "monthly_amount": amount,
        "payment_type_label": payment_type.label,
        "gateway_label": gateway.label,
        "months": rows,
    }


def _assert_in_order(chosen: list[datetime.date], unpaid: list[datetime.date]) -> None:
    """Months are paid in order: the choice must be exactly the next
    len(chosen) unpaid months — the earliest unpaid first, no gaps."""
    if not chosen:
        raise ValidationError({"months": ["Choose at least one month to pay."]})
    outside = [m for m in chosen if m not in unpaid]
    if outside:
        raise ValidationError(
            {
                "months": [
                    "These months can't be paid now (already paid, or more than "
                    f"{ADVANCE_MONTHS} months ahead): " + ", ".join(f"{m:%B %Y}" for m in outside)
                ]
            },
            code="month_not_payable",
        )
    expected = unpaid[: len(chosen)]
    if chosen != expected:
        missing = next(m for m in expected if m not in chosen)
        raise ValidationError(
            {
                "months": [
                    f"Months are paid in order. Please include {missing:%B %Y} "
                    "first — earlier unpaid months must be paid before later ones."
                ]
            },
            code="month_out_of_order",
        )


def start(person, *, months: list[datetime.date], user) -> tuple[OnlinePayment, dict]:
    """Open one gateway checkout for the chosen months, at today's monthly
    fee per month. The months must be the next unpaid ones in order
    (_assert_in_order). Any earlier unfinished checkout of this student's
    is closed first (one payment window at a time).

    The earlier checkout is checked with the gateway *before* working out
    the unpaid months: if it actually took the money, those months are
    recorded and the student is told — never a second window (and a
    second charge) for the same months."""
    settled = _settle_open_checkouts(person)
    if settled:
        recorded: set[datetime.date] = set()
        for attempt in settled:
            recorded.update(attempt.billing_periods or [])
            if attempt.billing_period is not None:
                recorded.add(attempt.billing_period)
        label = ", ".join(f"{m:%B %Y}" for m in sorted(recorded)) or "your earlier payment"
        raise EarlierPaymentCompleted(
            f"Your earlier payment for {label} went through and is now recorded "
            "— no need to pay it again. Check the months below and pay any that "
            "are still due."
        )

    q = quote(person, sync=False)
    if not q["available"]:
        raise ValidationError({"detail": q["reason"]}, code="cannot_pay_online")

    chosen = sorted(set(months))
    unpaid = [r["billing_period"] for r in q["months"] if r["status"] != "paid"]
    _assert_in_order(chosen, unpaid)

    payment_type = monthly_payment_type()
    if payment_type is None:  # retired between quote() and here
        raise ValidationError({"detail": "Your monthly fee isn't set up yet."})
    # Still-open earlier windows (checked above: not paid) stop here.
    online.close_all(OnlinePayment.objects.filter(person=person, payment_type=payment_type))

    period_label = (
        f"{chosen[0]:%B %Y}"
        if len(chosen) == 1
        else f"{len(chosen)} months, {chosen[0]:%b %Y} - {chosen[-1]:%b %Y}"
    )
    count = OnlinePayment.objects.filter(person=person).count() + 1
    return online.start_checkout(
        amount=q["monthly_amount"] * len(chosen),
        reference=f"PAY-{str(person.id)[:8]}-{count}",
        description=f"{payment_type.label} - {period_label} - {person}",
        customer=online._ledger_customer(person),
        notes={"person_id": str(person.id), "payment_type": payment_type.code},
        user=user,
        person=person,
        payment_type=payment_type,
        billing_period=chosen[0],
        billing_periods=chosen if len(chosen) > 1 else [],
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

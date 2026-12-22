"""A student paying their own monthly fee online from My payments
(apps.finance.payment.self_pay), against the fake gateway."""

import datetime
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.admissions.admission.tests.factories import AdmissionIntakeFactory
from apps.admissions.student.tests.factories import StudentFactory
from apps.core.tests.factories import FeeStructureFactory, PaymentTypeFactory
from apps.finance.payment.models import Payment, PaymentLedgerStatus, PaymentMode
from apps.iam.models import Role, UserRole
from apps.iam.tests.factories import UserFactory
from apps.people.tests.factories import PersonFactory

URL = "/api/v1/students/me/payments/pay-online/"
GOOD = {"payload": {"signature": "good", "payment_id": "pay_self_1"}}


def _user_with_role(code, person=None):
    user = UserFactory(person=person or PersonFactory())
    UserRole.objects.create(
        user=user, role=Role.objects.get(code=code), valid_from=datetime.date(2020, 1, 1)
    )
    return user


def _student_client(monthly_fee="2500"):
    """A logged-in active student whose seat the fee chart prices."""
    PaymentTypeFactory(code="monthly_coaching_fee", label="Monthly Coaching Fee", is_recurring=True)
    if monthly_fee is not None:
        FeeStructureFactory(days_per_week=3, monthly_fee=monthly_fee)
    intake = AdmissionIntakeFactory(days_per_week=3)
    user = _user_with_role("student")
    StudentFactory(person=user.person, admission=intake.admission, residential=False)
    client = APIClient()
    client.force_authenticate(user)
    return client, user


def _this_month():
    return timezone.localdate().replace(day=1)


@pytest.mark.django_db
def test_a_student_sees_this_months_fee_from_the_fee_chart(seeded_roles, fake_gateway):
    client, _ = _student_client()

    response = client.get(URL)

    assert response.status_code == 200, response.data
    assert response.data["available"] is True
    assert response.data["amount"] == "2500.00"
    assert response.data["payment_type_label"] == "Monthly Coaching Fee"
    assert response.data["billing_period"] == _this_month().isoformat()


@pytest.mark.django_db
def test_a_student_pays_online_and_the_month_is_recorded_and_settled(seeded_roles, fake_gateway):
    client, user = _student_client()

    started = client.post(URL)
    attempt_id = started.data["online_payment"]["id"]
    confirmed = client.post(f"{URL}{attempt_id}/confirm/", GOOD, format="json")

    assert started.status_code == 200, started.data
    assert confirmed.status_code == 200, confirmed.data
    assert confirmed.data["status"] == "paid"
    payment = Payment.objects.get(person=user.person)
    assert payment.amount == Decimal("2500.00")
    assert payment.billing_period == _this_month()
    assert payment.payment_mode == PaymentMode.GATEWAY
    assert payment.status == PaymentLedgerStatus.SETTLED

    after = client.get(URL)
    assert after.data["available"] is False
    assert after.data["reason"] == "This month is already paid."
    assert client.post(URL).status_code == 400


@pytest.mark.django_db
def test_the_amount_always_comes_from_the_server(seeded_roles, fake_gateway):
    client, _ = _student_client()

    started = client.post(URL, {"amount": "1.00", "person": str(PersonFactory().id)}, format="json")

    assert started.data["online_payment"]["amount"] == "2500.00"


@pytest.mark.django_db
def test_a_forged_confirmation_records_nothing(seeded_roles, fake_gateway):
    client, user = _student_client()
    attempt_id = client.post(URL).data["online_payment"]["id"]

    bad = {"payload": {"signature": "forged", "payment_id": "pay_x"}}
    response = client.post(f"{URL}{attempt_id}/confirm/", bad, format="json")

    assert response.status_code >= 400
    assert not Payment.objects.filter(person=user.person).exists()


@pytest.mark.django_db
def test_a_student_cannot_confirm_another_students_checkout(seeded_roles, fake_gateway):
    owner, _ = _student_client()
    attempt_id = owner.post(URL).data["online_payment"]["id"]
    other = APIClient()
    other.force_authenticate(_user_with_role("student"))

    response = other.post(f"{URL}{attempt_id}/confirm/", GOOD, format="json")

    assert response.status_code == 404


@pytest.mark.django_db
def test_no_price_in_the_chart_means_no_online_payment(seeded_roles, fake_gateway):
    client, _ = _student_client(monthly_fee=None)

    quote = client.get(URL)
    started = client.post(URL)

    assert quote.data["available"] is False
    assert "contact the academy office" in quote.data["reason"]
    assert started.status_code == 400


@pytest.mark.django_db
def test_no_gateway_configured_means_no_online_payment(seeded_roles, settings):
    settings.PAYMENT_GATEWAY = ""
    client, _ = _student_client()

    quote = client.get(URL)

    assert quote.data["available"] is False
    assert quote.data["reason"] == "Online payment isn't available right now."


@pytest.mark.django_db
@pytest.mark.parametrize("role_code", ["parent", "coach", "accounts"])
def test_roles_without_pay_own_fees_cannot_use_it(seeded_roles, fake_gateway, role_code):
    client = APIClient()
    client.force_authenticate(_user_with_role(role_code))

    assert client.get(URL).status_code == 403
    assert client.post(URL).status_code == 403


@pytest.mark.django_db
def test_a_student_still_cannot_use_the_staff_payment_desk(seeded_roles, fake_gateway):
    client, user = _student_client()
    fee = PaymentTypeFactory(code="kit", is_recurring=False)

    checkout = client.post(
        "/api/v1/payments/online/checkout/",
        {"person": str(user.person_id), "payment_type": str(fee.id), "amount": "1.00"},
        format="json",
    )
    record = client.post(
        "/api/v1/payments/record/",
        {
            "person": str(user.person_id),
            "payment_type": str(fee.id),
            "amount": "1.00",
            "payment_mode": "cash",
            "payment_date": "2026-12-01",
        },
        format="json",
    )

    assert checkout.status_code == 403
    assert record.status_code == 403


# --- My payments history, one year at a time --- #

HISTORY = "/api/v1/students/me/payments/"


def _history_client():
    from apps.finance.payment.tests.factories import PaymentFactory

    user = _user_with_role("student")
    StudentFactory(person=user.person)
    monthly = PaymentTypeFactory(code="monthly_coaching_fee", is_recurring=True)
    this_year = timezone.localdate().year
    # Paid in January for last December: belongs to last year.
    PaymentFactory(
        person=user.person,
        payment_type=monthly,
        billing_period=datetime.date(this_year - 1, 12, 1),
        payment_date=datetime.date(this_year, 1, 5),
    )
    PaymentFactory(
        person=user.person,
        payment_type=monthly,
        billing_period=datetime.date(this_year, 2, 1),
        payment_date=datetime.date(this_year, 2, 3),
    )
    PaymentFactory(
        person=user.person,
        payment_type=monthly,
        billing_period=datetime.date(this_year - 3, 5, 1),
        payment_date=datetime.date(this_year - 3, 5, 2),
    )
    PaymentFactory(payment_type=monthly)  # someone else's
    client = APIClient()
    client.force_authenticate(user)
    return client, this_year


@pytest.mark.django_db
def test_history_loads_only_the_current_year_by_default(seeded_roles):
    client, this_year = _history_client()

    data = client.get(HISTORY).data

    assert data["year"] == this_year
    assert [p["billing_period"] for p in data["history"]] == [f"{this_year}-02-01"]


@pytest.mark.django_db
def test_history_lists_only_years_with_payments_plus_this_year(seeded_roles):
    client, this_year = _history_client()

    data = client.get(HISTORY).data

    assert data["years"] == [this_year, this_year - 1, this_year - 3]


@pytest.mark.django_db
def test_a_month_belongs_to_the_year_it_pays_for_not_when_it_was_paid(seeded_roles):
    client, this_year = _history_client()

    data = client.get(HISTORY, {"year": this_year - 1}).data

    assert data["year"] == this_year - 1
    assert [p["billing_period"] for p in data["history"]] == [f"{this_year - 1}-12-01"]


@pytest.mark.django_db
def test_a_nonsense_year_falls_back_to_the_current_year(seeded_roles):
    client, this_year = _history_client()

    assert client.get(HISTORY, {"year": "abc"}).data["year"] == this_year

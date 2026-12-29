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
from apps.finance.payment.models import OnlinePayment, Payment, PaymentLedgerStatus, PaymentMode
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


def _student_client(monthly_fee="2500", admitted=None):
    """A logged-in active student whose seat the fee chart prices, admitted
    this month unless `admitted` says otherwise (earlier = arrears)."""
    PaymentTypeFactory(code="monthly_coaching_fee", label="Monthly Coaching Fee", is_recurring=True)
    if monthly_fee is not None:
        FeeStructureFactory(days_per_week=3, monthly_fee=monthly_fee)
    intake = AdmissionIntakeFactory(days_per_week=3)
    user = _user_with_role("student")
    StudentFactory(
        person=user.person,
        admission=intake.admission,
        residential=False,
        admission_date=admitted or timezone.localdate(),
    )
    client = APIClient()
    client.force_authenticate(user)
    return client, user


def _this_month():
    return timezone.localdate().replace(day=1)


def _month(n):
    """The month `n` months after this one."""
    m = _this_month()
    total = m.year * 12 + m.month - 1 + n
    return datetime.date(total // 12, total % 12 + 1, 1)


def _pay(client, *months):
    return client.post(URL, {"months": [m.isoformat() for m in months]}, format="json")


@pytest.mark.django_db
def test_a_student_sees_this_month_and_the_next_12_with_the_fee(seeded_roles, fake_gateway):
    client, _ = _student_client()

    response = client.get(URL)

    assert response.status_code == 200, response.data
    data = response.data
    assert data["available"] is True
    assert data["monthly_amount"] == "2500.00"
    assert data["payment_type_label"] == "Monthly Coaching Fee"
    assert [m["billing_period"] for m in data["months"]] == [
        _month(n).isoformat() for n in range(13)
    ]
    assert {m["status"] for m in data["months"]} == {"due"}


@pytest.mark.django_db
def test_a_student_pays_this_month_online_and_it_is_recorded_for_approval(
    seeded_roles, fake_gateway
):
    client, user = _student_client()

    started = _pay(client, _this_month())
    attempt_id = started.data["online_payment"]["id"]
    confirmed = client.post(f"{URL}{attempt_id}/confirm/", GOOD, format="json")

    assert started.status_code == 200, started.data
    assert confirmed.status_code == 200, confirmed.data
    assert confirmed.data["status"] == "paid"
    payment = Payment.objects.get(person=user.person)
    assert payment.amount == Decimal("2500.00")
    assert payment.billing_period == _this_month()
    assert payment.payment_mode == PaymentMode.GATEWAY
    # Receipt now; invoice only once the academy approves it.
    assert payment.status == PaymentLedgerStatus.CONFIRMED
    assert payment.invoice_no is None

    months = client.get(URL).data["months"]
    assert months[0]["status"] == "paid"
    assert _pay(client, _this_month()).status_code == 400


@pytest.mark.django_db
def test_several_months_in_one_payment_become_one_payment_each(seeded_roles, fake_gateway):
    client, user = _student_client()
    chosen = [_month(0), _month(1), _month(2), _month(3)]

    started = _pay(client, *chosen)
    attempt_id = started.data["online_payment"]["id"]
    client.post(f"{URL}{attempt_id}/confirm/", GOOD, format="json")

    assert started.data["online_payment"]["amount"] == "10000.00"
    payments = Payment.objects.filter(person=user.person).order_by("billing_period")
    assert [p.billing_period for p in payments] == chosen
    assert {p.amount for p in payments} == {Decimal("2500.00")}
    assert {p.status for p in payments} == {PaymentLedgerStatus.CONFIRMED}
    assert all(p.confirmation_no and p.invoice_no is None for p in payments)
    statuses = {m["billing_period"]: m["status"] for m in client.get(URL).data["months"]}
    assert [statuses[m.isoformat()] for m in chosen] == ["paid"] * 4
    assert statuses[_month(4).isoformat()] == "due"


@pytest.mark.django_db
def test_a_student_can_pay_all_13_months_at_once(seeded_roles, fake_gateway):
    client, user = _student_client()
    every = [_month(n) for n in range(13)]

    attempt_id = _pay(client, *every).data["online_payment"]["id"]
    client.post(f"{URL}{attempt_id}/confirm/", GOOD, format="json")

    assert Payment.objects.filter(person=user.person).count() == 13
    after = client.get(URL).data
    assert after["available"] is False
    assert after["reason"].startswith("You've paid every month up to")


@pytest.mark.django_db
def test_more_than_12_months_ahead_cannot_be_paid(seeded_roles, fake_gateway):
    client, _ = _student_client()

    response = _pay(client, _month(13))

    assert response.status_code == 400


@pytest.mark.django_db
def test_a_month_before_admission_cannot_be_paid(seeded_roles, fake_gateway):
    client, _ = _student_client()

    assert _pay(client, _month(-1)).status_code == 400


@pytest.mark.django_db
def test_no_months_chosen_is_refused(seeded_roles, fake_gateway):
    client, _ = _student_client()

    assert client.post(URL, {"months": []}, format="json").status_code == 400


@pytest.mark.django_db
def test_a_month_recorded_meanwhile_is_not_recorded_twice_and_is_flagged(
    seeded_roles, fake_gateway
):
    from apps.finance.payment.models import OnlinePayment
    from apps.finance.payment.tests.factories import PaymentFactory

    client, user = _student_client()
    attempt_id = _pay(client, _month(0), _month(1)).data["online_payment"]["id"]
    # The office records month 1 by hand while the window is open.
    PaymentFactory(
        person=user.person,
        payment_type=OnlinePayment.objects.get(pk=attempt_id).payment_type,
        billing_period=_month(1),
    )

    client.post(f"{URL}{attempt_id}/confirm/", GOOD, format="json")

    assert Payment.objects.filter(person=user.person, billing_period=_month(0)).count() == 1
    assert Payment.objects.filter(person=user.person, billing_period=_month(1)).count() == 1
    note = OnlinePayment.objects.get(pk=attempt_id).note
    assert "Refund ₹2500.00" in note


@pytest.mark.django_db
def test_the_amount_always_comes_from_the_server(seeded_roles, fake_gateway):
    client, _ = _student_client()

    started = client.post(
        URL,
        {
            "months": [_this_month().isoformat()],
            "amount": "1.00",
            "person": str(PersonFactory().id),
        },
        format="json",
    )

    assert started.data["online_payment"]["amount"] == "2500.00"


@pytest.mark.django_db
def test_a_forged_confirmation_records_nothing(seeded_roles, fake_gateway):
    client, user = _student_client()
    attempt_id = _pay(client, _this_month()).data["online_payment"]["id"]

    bad = {"payload": {"signature": "forged", "payment_id": "pay_x"}}
    response = client.post(f"{URL}{attempt_id}/confirm/", bad, format="json")

    assert response.status_code >= 400
    assert not Payment.objects.filter(person=user.person).exists()


@pytest.mark.django_db
def test_a_student_cannot_confirm_another_students_checkout(seeded_roles, fake_gateway):
    owner, _ = _student_client()
    attempt_id = _pay(owner, _this_month()).data["online_payment"]["id"]
    other = APIClient()
    other.force_authenticate(_user_with_role("student"))

    response = other.post(f"{URL}{attempt_id}/confirm/", GOOD, format="json")

    assert response.status_code == 404


@pytest.mark.django_db
def test_no_price_in_the_chart_means_no_online_payment(seeded_roles, fake_gateway):
    client, _ = _student_client(monthly_fee=None)

    quote = client.get(URL)
    started = _pay(client, _this_month())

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
@pytest.mark.parametrize("role_code", ["coach", "accounts"])
def test_roles_without_pay_own_fees_cannot_use_it(seeded_roles, fake_gateway, role_code):
    client = APIClient()
    client.force_authenticate(_user_with_role(role_code))

    assert client.get(URL).status_code == 403
    assert _pay(client, _this_month()).status_code == 403


@pytest.mark.django_db
def test_a_parent_cannot_pay_through_the_students_own_endpoint(seeded_roles, fake_gateway):
    """Parents hold payment_self so they can pay for a child
    (parents/me/children/{id}/payments/pay-online/). This student-only
    "me" endpoint always uses the login's own person — a parent has no
    student fee there, so nothing is payable and no checkout opens."""
    client = APIClient()
    client.force_authenticate(_user_with_role("parent"))

    quote = client.get(URL)
    pay = _pay(client, _this_month())

    assert quote.status_code == 200
    assert quote.data["available"] is False
    assert quote.data["months"] == []
    assert pay.status_code == 400
    assert OnlinePayment.objects.count() == 0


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


# --- Paying in order --- #


@pytest.mark.django_db
def test_an_upcoming_month_cannot_be_paid_before_this_month(seeded_roles, fake_gateway):
    client, _ = _student_client()

    response = _pay(client, _month(1))

    assert response.status_code == 400
    assert f"Please include {_this_month():%B %Y}" in str(response.data)


@pytest.mark.django_db
def test_months_cannot_skip_a_gap(seeded_roles, fake_gateway):
    client, _ = _student_client()

    response = _pay(client, _month(0), _month(2))

    assert response.status_code == 400
    assert f"{_month(1):%B %Y}" in str(response.data)


@pytest.mark.django_db
def test_months_paid_one_at_a_time_in_order_all_work(seeded_roles, fake_gateway):
    client, user = _student_client()

    for n in range(3):
        started = _pay(client, _month(n))
        assert started.status_code == 200, started.data
        attempt_id = started.data["online_payment"]["id"]
        payload = {"payload": {"signature": "good", "payment_id": f"pay_seq_{n}"}}
        confirm = client.post(f"{URL}{attempt_id}/confirm/", payload, format="json")
        assert confirm.status_code == 200, confirm.data

    assert Payment.objects.filter(person=user.person).count() == 3


@pytest.mark.django_db
def test_a_month_the_office_already_recorded_is_skipped_over(seeded_roles, fake_gateway):
    from apps.finance.payment.tests.factories import PaymentFactory

    client, user = _student_client()
    PaymentFactory(
        person=user.person,
        payment_type=PaymentTypeFactory(is_recurring=True, code="older_fee"),
        billing_period=_month(1),
        payment_date=timezone.localdate(),
    )

    assert _pay(client, _month(0), _month(2)).status_code == 200


@pytest.mark.django_db
def test_unpaid_months_since_admission_are_overdue_and_come_first(seeded_roles, fake_gateway):
    client, _ = _student_client(admitted=_month(-3) + datetime.timedelta(days=9))

    months = client.get(URL).data["months"]

    assert [m["billing_period"] for m in months[:4]] == [
        _month(n).isoformat() for n in (-3, -2, -1, 0)
    ]
    assert [m["status"] for m in months[:4]] == ["overdue", "overdue", "overdue", "due"]
    assert months[-1]["billing_period"] == _month(12).isoformat()
    assert _pay(client, _this_month()).status_code == 400
    assert _pay(client, _month(-2)).status_code == 400


@pytest.mark.django_db
def test_paying_the_arrears_then_brings_the_student_up_to_date(seeded_roles, fake_gateway):
    client, user = _student_client(admitted=_month(-2))

    started = _pay(client, _month(-2), _month(-1), _month(0))
    assert started.status_code == 200, started.data
    attempt_id = started.data["online_payment"]["id"]
    client.post(f"{URL}{attempt_id}/confirm/", GOOD, format="json")

    assert Payment.objects.filter(person=user.person).count() == 3
    months = client.get(URL).data["months"]
    # Arrears gone; the grid starts at this month again (now paid).
    assert months[0] == {"billing_period": _this_month().isoformat(), "status": "paid"}
    assert months[1] == {"billing_period": _month(1).isoformat(), "status": "due"}


@pytest.mark.django_db
def test_paid_months_before_the_first_unpaid_one_are_not_shown(seeded_roles, fake_gateway):
    from apps.finance.payment.tests.factories import PaymentFactory

    client, user = _student_client(admitted=_month(-2))
    fee = PaymentTypeFactory(is_recurring=True, code="older_fee")
    for n in (-2, -1):
        PaymentFactory(
            person=user.person,
            payment_type=fee,
            billing_period=_month(n),
            payment_date=timezone.localdate(),
        )

    months = client.get(URL).data["months"]

    assert months[0] == {"billing_period": _this_month().isoformat(), "status": "due"}


# --- Closing the checkout window, then paying again --- #


@pytest.mark.django_db
def test_closing_the_window_without_paying_lets_the_same_months_be_paid_again(
    seeded_roles, fake_gateway
):
    client, user = _student_client()
    first = _pay(client, _this_month())
    assert first.status_code == 200, first.data

    # The window was closed: the gateway has no payment on that order.
    again = _pay(client, _this_month())

    assert again.status_code == 200, again.data
    assert again.data["online_payment"]["id"] != first.data["online_payment"]["id"]
    assert OnlinePayment.objects.get(pk=first.data["online_payment"]["id"]).status == "cancelled"
    assert not Payment.objects.filter(person=user.person).exists()


@pytest.mark.django_db
def test_an_earlier_window_that_did_take_the_money_is_not_charged_twice(seeded_roles, fake_gateway):
    from apps.finance.payment.gateways.base import GatewayStatus

    client, user = _student_client()
    first = _pay(client, _this_month(), _month(1))
    order = OnlinePayment.objects.get(pk=first.data["online_payment"]["id"]).gateway_id
    # Paid at the gateway (e.g. UPI went through as the window closed),
    # but the browser never reported it.
    fake_gateway.statuses[order] = GatewayStatus(state="paid", payment_id="pay_late")

    again = _pay(client, _this_month(), _month(1))

    assert again.status_code == 409
    assert again.data["code"] == "earlier_payment_completed"
    assert "went through" in again.data["message"]
    assert OnlinePayment.objects.filter(person=user.person).count() == 1  # no 2nd window
    assert set(
        Payment.objects.filter(person=user.person).values_list("billing_period", flat=True)
    ) == {_this_month(), _month(1)}


@pytest.mark.django_db
def test_the_month_grid_picks_up_a_payment_that_went_through_after_the_window_closed(
    seeded_roles, fake_gateway
):
    from apps.finance.payment.gateways.base import GatewayStatus

    client, _ = _student_client()
    first = _pay(client, _this_month())
    order = OnlinePayment.objects.get(pk=first.data["online_payment"]["id"]).gateway_id
    fake_gateway.statuses[order] = GatewayStatus(state="paid", payment_id="pay_late")

    grid = client.get(URL)

    assert grid.data["months"][0]["status"] == "paid"

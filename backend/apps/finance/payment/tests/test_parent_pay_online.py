"""A parent paying their own child's monthly fee online
(/parents/me/children/{id}/payments/pay-online/) — the student self-pay
flow (apps.finance.payment.self_pay) run for a guardian-checked child."""

from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.admissions.admission.tests.factories import AdmissionIntakeFactory
from apps.admissions.student.tests.factories import StudentFactory
from apps.finance.payment.models import Payment, PaymentLedgerStatus
from apps.people.tests.factories import GuardianFactory, StudentGuardianFactory

from .test_self_pay import GOOD, _student_client, _this_month, _user_with_role


def _url(student_id):
    return f"/api/v1/parents/me/children/{student_id}/payments/pay-online/"


def _parent_of(student):
    """A logged-in parent who is a guardian of `student`."""
    user = _user_with_role("parent")
    StudentGuardianFactory(student=student, guardian=GuardianFactory(person=user.person))
    client = APIClient()
    client.force_authenticate(user)
    return client, user


def _child():
    """An active student the fee chart prices (same setup as student self-pay).
    The fee chart and payment type are created once per test and shared by
    every further child, like real siblings at one branch."""
    from apps.core.models import FeeStructure

    if not FeeStructure.objects.exists():
        _, student_user = _student_client()
        return student_user.person.students.get()
    intake = AdmissionIntakeFactory(days_per_week=3)
    return StudentFactory(
        admission=intake.admission, residential=False, admission_date=timezone.localdate()
    )


@pytest.mark.django_db
def test_a_parent_sees_the_childs_months_and_fee(seeded_roles, fake_gateway):
    child = _child()
    client, _ = _parent_of(child)

    response = client.get(_url(child.id))

    assert response.status_code == 200, response.data
    assert response.data["available"] is True
    assert response.data["monthly_amount"] == "2500.00"


@pytest.mark.django_db
def test_a_parent_pays_the_childs_month_and_it_lands_on_the_childs_ledger(
    seeded_roles, fake_gateway
):
    child = _child()
    client, parent = _parent_of(child)

    started = client.post(_url(child.id), {"months": [_this_month().isoformat()]}, format="json")
    attempt_id = started.data["online_payment"]["id"]
    confirmed = client.post(f"{_url(child.id)}{attempt_id}/confirm/", GOOD, format="json")

    assert started.status_code == 200, started.data
    assert confirmed.status_code == 200, confirmed.data
    payment = Payment.objects.get(person=child.person)
    assert payment.amount == Decimal("2500.00")
    assert payment.status == PaymentLedgerStatus.CONFIRMED  # invoice after approval
    assert not Payment.objects.filter(person=parent.person).exists()


@pytest.mark.django_db
def test_a_parent_cannot_quote_or_pay_for_another_familys_child(seeded_roles, fake_gateway):
    own_child = _child()
    other_child = _child()
    client, _ = _parent_of(own_child)

    assert client.get(_url(other_child.id)).status_code == 404
    paid = client.post(_url(other_child.id), {"months": [_this_month().isoformat()]}, format="json")
    assert paid.status_code == 404
    assert not Payment.objects.filter(person=other_child.person).exists()


@pytest.mark.django_db
def test_a_parent_cannot_confirm_another_familys_checkout(seeded_roles, fake_gateway):
    other_child = _child()
    other_parent, _ = _parent_of(other_child)
    attempt_id = other_parent.post(
        _url(other_child.id), {"months": [_this_month().isoformat()]}, format="json"
    ).data["online_payment"]["id"]
    own_child = _child()
    client, _ = _parent_of(own_child)

    # Own child in the URL, someone else's checkout id.
    response = client.post(f"{_url(own_child.id)}{attempt_id}/confirm/", GOOD, format="json")

    assert response.status_code == 404
    assert not Payment.objects.filter(person=other_child.person).exists()


@pytest.mark.django_db
def test_the_amount_always_comes_from_the_server(seeded_roles, fake_gateway):
    child = _child()
    client, _ = _parent_of(child)

    started = client.post(
        _url(child.id),
        {"months": [_this_month().isoformat()], "amount": "1.00"},
        format="json",
    )

    assert started.data["online_payment"]["amount"] == "2500.00"


@pytest.mark.django_db
@pytest.mark.parametrize("role_code", ["coach", "accounts"])
def test_non_parents_cannot_use_the_parent_endpoint(seeded_roles, fake_gateway, role_code):
    child = _child()
    user = _user_with_role(role_code)
    StudentGuardianFactory(student=child, guardian=GuardianFactory(person=user.person))
    client = APIClient()
    client.force_authenticate(user)

    assert client.get(_url(child.id)).status_code == 403


@pytest.mark.django_db
def test_a_parent_still_cannot_pay_through_the_student_endpoint(seeded_roles, fake_gateway):
    """The parent's own Person isn't a student: the student URL quotes
    nothing payable for them, so it can't be used to pay anyone's fee."""
    child = _child()
    client, _ = _parent_of(child)

    quote = client.get("/api/v1/students/me/payments/pay-online/")
    paid = client.post(
        "/api/v1/students/me/payments/pay-online/",
        {"months": [_this_month().isoformat()]},
        format="json",
    )

    assert quote.data["available"] is False
    assert paid.status_code == 400
    assert not Payment.objects.exists()


@pytest.mark.django_db
def test_a_parent_still_cannot_use_the_staff_payment_desk(seeded_roles, fake_gateway):
    child = _child()
    client, _ = _parent_of(child)

    response = client.post(
        "/api/v1/payments/record/", {"person": str(child.person_id)}, format="json"
    )

    assert response.status_code == 403

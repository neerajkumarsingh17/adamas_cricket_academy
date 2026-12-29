""" "Send payment link" is paused with PAYMENT_LINKS_ENABLED=false: no new
link goes out from either the Payments page or the admission fee step, the
setup payload tells the frontend to hide the option, and links already sent
can still be resent or cancelled.
"""

import datetime
from decimal import Decimal

import pytest
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.admissions.admission import online_payment
from apps.admissions.admission.tests.test_online_payment import _ready_admission
from apps.core.tests.factories import PaymentTypeFactory
from apps.finance.payment import online
from apps.finance.payment.models import OnlinePayment
from apps.iam.models import Role, UserRole
from apps.iam.tests.factories import UserFactory
from apps.people.tests.factories import PersonFactory

pytestmark = [pytest.mark.usefixtures("fake_gateway"), pytest.mark.django_db]


@pytest.fixture
def links_off(settings):
    settings.PAYMENT_LINKS_ENABLED = False


def _accounts_client():
    user = UserFactory()
    UserRole.objects.create(
        user=user, role=Role.objects.get(code="accounts"), valid_from=datetime.date(2020, 1, 1)
    )
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_setup_says_links_are_off(seeded_roles, links_off):
    response = _accounts_client().get("/api/v1/payments/online/setup/")

    assert response.data == {"gateway": "fake", "label": "Fake Pay", "links": False}


def test_payments_page_cannot_send_a_link(seeded_roles, links_off):
    fee = PaymentTypeFactory(code="monthly_coaching_fee", is_recurring=True)

    response = _accounts_client().post(
        "/api/v1/payments/online/send-link/",
        {
            "person": str(PersonFactory().id),
            "payment_type": str(fee.id),
            "billing_period": "2026-10-01",
            "amount": "2500.00",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "turned off" in str(response.data)
    assert not OnlinePayment.objects.exists()


def test_admission_fee_step_cannot_send_a_link(links_off):
    admission = _ready_admission()

    with pytest.raises(ValidationError):
        online_payment.send_link(admission, user=UserFactory())

    assert not OnlinePayment.objects.exists()


def test_a_link_sent_before_the_pause_can_still_be_resent_and_cancelled(settings):
    attempt = online.send_ledger_link(
        person=PersonFactory(),
        payment_type=PaymentTypeFactory(code="monthly_coaching_fee", is_recurring=True),
        billing_period=datetime.date(2026, 10, 1),
        amount=Decimal("2500"),
        user=UserFactory(),
    )
    settings.PAYMENT_LINKS_ENABLED = False

    online.resend_link(attempt)
    online.cancel_link(attempt)

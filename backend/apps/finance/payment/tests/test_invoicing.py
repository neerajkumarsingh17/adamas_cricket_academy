"""GST Tax Invoice + Receipt (apps.finance.payment.invoicing)."""

import datetime
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.finance.payment import invoicing, services
from apps.finance.payment.models import Invoice
from apps.iam.models import Role, UserRole
from apps.iam.tests.factories import UserFactory

from .factories import PaymentFactory

# --- GST split and words --- #


def test_a_2500_west_bengal_payment_splits_into_cgst_and_sgst():
    amounts = invoicing.split_gst(Decimal("2500.00"), intra_state=True)

    assert amounts == {
        "taxable_value": Decimal("2119.00"),
        "cgst_amount": Decimal("190.50"),
        "sgst_amount": Decimal("190.50"),
        "igst_amount": None,
        "total_value": Decimal("2500.00"),
    }


def test_an_inter_state_payment_is_all_igst():
    amounts = invoicing.split_gst(Decimal("2500.00"), intra_state=False)

    assert amounts["taxable_value"] == Decimal("2119.00")
    assert amounts["igst_amount"] == Decimal("381.00")
    assert amounts["cgst_amount"] == amounts["sgst_amount"] == Decimal("0.00")


@pytest.mark.parametrize(
    "amount,words",
    [
        ("2500", "Rupees Two Thousand Five Hundred Only"),
        ("190.50", "Rupees One Hundred Ninety and Fifty Paise Only"),
        ("125000", "Rupees One Lakh Twenty Five Thousand Only"),
        (
            "23456789",
            "Rupees Two Crore Thirty Four Lakh Fifty Six Thousand Seven Hundred Eighty Nine Only",
        ),
        ("0", "Rupees Zero Only"),
    ],
)
def test_amount_in_words_uses_lakh_and_crore(amount, words):
    assert invoicing.amount_in_words(Decimal(amount)) == words


# --- Numbering --- #


@pytest.mark.django_db
def test_numbers_are_sequential_per_financial_year_and_restart_in_april():
    march = datetime.date(2027, 3, 31)
    april = datetime.date(2027, 4, 1)

    first = invoicing.next_document_number("ACA", on=march)
    second = invoicing.next_document_number("ACA", on=march)
    new_year = invoicing.next_document_number("ACA", on=april)
    receipt = invoicing.next_document_number("RCT", on=march)

    assert (first, second) == ("ACA/2026-27/00001", "ACA/2026-27/00002")
    assert new_year == "ACA/2027-28/00001"
    assert receipt == "RCT/2026-27/00001"  # its own series


# --- Issuing --- #


def _approver():
    return UserFactory()


@pytest.mark.django_db
def test_a_recorded_payment_gets_a_receipt_number_but_no_invoice(seeded_roles):
    from apps.core.tests.factories import PaymentTypeFactory
    from apps.people.tests.factories import PersonFactory

    payment = services.record_payment(
        PersonFactory(),
        payment_type=PaymentTypeFactory(is_recurring=False),
        amount=Decimal("2500.00"),
        payment_mode="upi",
        payment_date=datetime.date.today(),
        user=UserFactory(),
    )

    assert payment.confirmation_no.startswith(f"RCT/{invoicing.financial_year()}/")
    assert not Invoice.objects.filter(payment=payment).exists()


@pytest.mark.django_db
def test_an_invoice_is_never_issued_for_an_unapproved_payment():
    with pytest.raises(ValueError):
        invoicing.issue_invoice(PaymentFactory())


@pytest.mark.django_db
def test_approving_a_west_bengal_payment_issues_the_gst_invoice(settings):
    from apps.people.tests.factories import PersonFactory

    payment = PaymentFactory(amount="2500.00", person=PersonFactory(state="West Bengal"))

    services.mark_settled(payment, user=_approver())

    invoice = Invoice.objects.get(payment=payment)
    assert invoice.invoice_number.startswith(f"ACA/{invoicing.financial_year()}/")
    assert payment.invoice_no == invoice.invoice_number
    assert (invoice.taxable_value, invoice.cgst_amount, invoice.sgst_amount) == (
        Decimal("2119.00"),
        Decimal("190.50"),
        Decimal("190.50"),
    )
    assert invoice.igst_amount is None
    assert invoice.total_value == Decimal("2500.00")
    assert invoice.sac_code == "999659"


@pytest.mark.django_db
def test_a_guardian_outside_west_bengal_is_billed_igst():
    from apps.admissions.student.tests.factories import StudentFactory
    from apps.people.models import Guardian, StudentGuardian
    from apps.people.tests.factories import PersonFactory

    student = StudentFactory(person=PersonFactory(state="West Bengal"))
    guardian_person = PersonFactory(state="Odisha", first_name="Ravi", last_name="Das")
    guardian = Guardian.objects.create(person=guardian_person)
    StudentGuardian.objects.create(
        student=student, guardian=guardian, relationship="father", is_primary=True
    )
    payment = PaymentFactory(amount="2500.00", person=student.person)

    services.mark_settled(payment, user=_approver())

    invoice = Invoice.objects.get(payment=payment)
    assert invoice.place_of_supply == "Odisha"
    assert invoice.igst_amount == Decimal("381.00")
    assert invoice.billed_to_name == "Ravi Das"
    assert invoice.billed_to_detail.startswith("Parent/Guardian of ")
    assert student.student_code in invoice.billed_to_detail


# --- PDFs --- #


def _staff_client():
    user = UserFactory()
    UserRole.objects.create(
        user=user,
        role=Role.objects.get(code="administration"),
        valid_from=datetime.date(2020, 1, 1),
    )
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.mark.django_db
def test_the_invoice_pdf_is_rendered_once_then_served_from_storage(seeded_roles):
    payment = PaymentFactory(amount="2500.00")
    services.mark_settled(payment, user=_approver())
    client = _staff_client()

    first = client.get(f"/api/v1/payments/{payment.id}/invoice.pdf/")
    invoice = Invoice.objects.get(payment=payment)
    second = client.get(f"/api/v1/payments/{payment.id}/invoice.pdf/")

    assert first.status_code == 200
    assert first.content.startswith(b"%PDF")
    assert invoice.pdf.name.startswith(f"invoices/{invoice.financial_year}/ACA-")
    assert second.content == first.content


@pytest.mark.django_db
def test_the_receipt_is_available_before_approval_and_final_after(seeded_roles):
    payment = PaymentFactory(amount="2500.00")
    client = _staff_client()

    pending = client.get(f"/api/v1/payments/{payment.id}/receipt.pdf/")
    services.mark_settled(payment, user=_approver())
    verified = client.get(f"/api/v1/payments/{payment.id}/receipt.pdf/")

    assert pending.status_code == verified.status_code == 200
    assert pending.content.startswith(b"%PDF")
    assert Invoice.objects.get(payment=payment).receipt_pdf.name.startswith("receipts/")


@pytest.mark.django_db
def test_the_sac_code_is_stored_but_never_printed():
    from django.template.loader import render_to_string

    payment = PaymentFactory(amount="2500.00")
    services.mark_settled(payment, user=_approver())
    invoice = Invoice.objects.get(payment=payment)

    html = render_to_string("payment/invoice.html", {"doc": invoicing.invoice_document(invoice)})

    assert invoice.sac_code == "999659"
    assert "999659" not in html
    assert "SAC" not in html
    assert "TAX INVOICE" in html and "19ABACA5780D1ZQ" in html


@pytest.mark.parametrize(
    "value,shown",
    [
        ("2500", "2,500.00"),
        ("2119", "2,119.00"),
        ("190.5", "190.50"),
        ("125000", "1,25,000.00"),
        ("12345678.9", "1,23,45,678.90"),
    ],
)
def test_amounts_use_indian_digit_grouping(value, shown):
    assert invoicing.format_inr(Decimal(value)) == shown


@pytest.mark.django_db
def test_a_storage_failure_still_serves_the_pdf(seeded_roles, monkeypatch):
    from django.db.models.fields.files import FieldFile

    payment = PaymentFactory(amount="2500.00")
    services.mark_settled(payment, user=_approver())

    def broken_save(*args, **kwargs):
        raise ValueError("Invalid endpoint: ")

    monkeypatch.setattr(FieldFile, "save", broken_save)

    response = _staff_client().get(f"/api/v1/payments/{payment.id}/invoice.pdf/")

    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")

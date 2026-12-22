"""The fee chart (core.FeeStructure): the admission desk and the monthly
fee both read their price from it."""

import datetime
import io
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.core.models import FeeStructure
from apps.core.services.fees import fee_structure_for
from apps.core.tests.factories import BranchFactory, FeeHeadFactory, FeeStructureFactory
from apps.iam.models import Role, UserRole
from apps.iam.tests.factories import UserFactory


def _seed():
    call_command("seed_direct_admission_masters", stdout=io.StringIO())


# --- The academy's chart, as seeded --- #


@pytest.mark.django_db
@pytest.mark.parametrize(
    "residential,days,origin,admission_fee,monthly_fee",
    [
        (False, 2, "indian", "7000.00", "2500.00"),
        (False, 3, "indian", "7000.00", "3500.00"),
        (True, None, "indian", "35000.00", "10000.00"),
        (True, None, "foreign", "40000.00", "11000.00"),
    ],
)
def test_the_seeded_chart_matches_the_academys_fee_structure(
    residential, days, origin, admission_fee, monthly_fee
):
    _seed()

    row = fee_structure_for(residential=residential, days_per_week=days, student_origin=origin)

    assert row is not None
    assert row.admission_fee == Decimal(admission_fee)
    assert row.monthly_fee == Decimal(monthly_fee)


@pytest.mark.django_db
def test_reseeding_keeps_a_price_changed_in_admin():
    _seed()
    row = fee_structure_for(residential=False, days_per_week=2, student_origin="indian")
    row.monthly_fee = Decimal("2700")
    row.save()

    _seed()

    assert FeeStructure.objects.count() == 4
    row.refresh_from_db()
    assert row.monthly_fee == Decimal("2700.00")


# --- Lookup rules --- #


@pytest.mark.django_db
def test_residential_ignores_days_per_week():
    row = FeeStructureFactory(seat_type="residential", days_per_week=None)

    assert fee_structure_for(residential=True, days_per_week=5) == row


@pytest.mark.django_db
def test_no_price_in_the_chart_is_none():
    FeeStructureFactory(days_per_week=2)

    assert fee_structure_for(residential=False, days_per_week=5) is None
    assert fee_structure_for(residential=False, days_per_week=2, student_origin="foreign") is None


@pytest.mark.django_db
def test_a_later_price_takes_over_from_its_date():
    FeeStructureFactory(monthly_fee="2500", effective_from=datetime.date(2026, 4, 1))
    FeeStructureFactory(monthly_fee="3000", effective_from=datetime.date(2027, 4, 1))

    before = fee_structure_for(residential=False, days_per_week=2, on=datetime.date(2027, 3, 31))
    after = fee_structure_for(residential=False, days_per_week=2, on=datetime.date(2027, 4, 1))

    assert before.monthly_fee == Decimal("2500.00")
    assert after.monthly_fee == Decimal("3000.00")


@pytest.mark.django_db
def test_an_inactive_price_is_ignored():
    FeeStructureFactory(is_active=False)

    assert fee_structure_for(residential=False, days_per_week=2) is None


@pytest.mark.django_db
def test_a_branch_price_beats_the_all_branch_price():
    belgharia, barasat = BranchFactory(code="ACAI"), BranchFactory(code="ACA")
    FeeStructureFactory(monthly_fee="2500")
    FeeStructureFactory(branch=belgharia, monthly_fee="2200")

    at_belgharia = fee_structure_for(residential=False, days_per_week=2, branch=belgharia)
    at_barasat = fee_structure_for(residential=False, days_per_week=2, branch=barasat)

    assert at_belgharia.monthly_fee == Decimal("2200.00")
    assert at_barasat.monthly_fee == Decimal("2500.00")


def test_non_residential_needs_a_package():
    with pytest.raises(ValidationError):
        FeeStructure(seat_type="non_residential", days_per_week=None).clean()


def test_residential_is_all_days():
    with pytest.raises(ValidationError):
        FeeStructure(seat_type="residential", days_per_week=3).clean()


# --- Where the price is used --- #


def _client(role):
    user = UserFactory()
    UserRole.objects.create(
        user=user, role=Role.objects.get(code=role), valid_from=datetime.date(2020, 1, 1)
    )
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.mark.django_db
def test_the_admission_shows_its_fee_from_the_chart(seeded_roles):
    from apps.admissions.admission.tests.factories import AdmissionIntakeFactory

    head = FeeHeadFactory(code="registration", label="Admission Fee", is_mandatory=True)
    FeeStructureFactory(
        seat_type="residential",
        days_per_week=None,
        student_origin="foreign",
        admission_fee="40000",
        monthly_fee="11000",
    )
    intake = AdmissionIntakeFactory(
        admission_category="residential",
        days_per_week=None,
        preferred_slot="",
        local_guardian_name="Local",
        local_guardian_mobile="+919800000009",
        student_origin="foreign",
    )

    response = _client("administration").get(f"/api/v1/admissions/{intake.admission_id}/")

    assert response.status_code == 200, response.data
    quote = response.data["fee_quote"]
    assert quote["admission_fee"] == "40000.00"
    assert quote["monthly_fee"] == "11000.00"
    assert str(quote["fee_head"]) == str(head.id)
    assert quote["name"] == "Residential · All days · Foreigner"


@pytest.mark.django_db
def test_an_admission_with_no_price_in_the_chart_has_no_quote(seeded_roles):
    from apps.admissions.admission.tests.factories import AdmissionIntakeFactory

    intake = AdmissionIntakeFactory(days_per_week=5)

    response = _client("administration").get(f"/api/v1/admissions/{intake.admission_id}/")

    assert response.data["fee_quote"] is None


@pytest.mark.django_db
def test_the_monthly_fee_comes_from_the_chart_before_the_batch(seeded_roles):
    from apps.academics.batch.tests.factories import BatchEnrollmentFactory, BatchFactory
    from apps.admissions.admission.tests.factories import AdmissionIntakeFactory
    from apps.admissions.student.tests.factories import StudentFactory

    FeeStructureFactory(days_per_week=2, monthly_fee="2500")
    intake = AdmissionIntakeFactory(days_per_week=2)
    student = StudentFactory(admission=intake.admission, residential=False)
    BatchEnrollmentFactory(student=student, batch=BatchFactory(monthly_fee="9999.00"))

    response = _client("administration").get(
        f"/api/v1/payments/current-fee/?person={student.person_id}"
    )

    assert response.status_code == 200
    assert response.data["amount"] == "2500.00"


@pytest.mark.django_db
def test_the_monthly_fee_falls_back_to_the_batch_without_a_chart_price(seeded_roles):
    from apps.academics.batch.tests.factories import BatchEnrollmentFactory, BatchFactory
    from apps.admissions.admission.tests.factories import AdmissionIntakeFactory
    from apps.admissions.student.tests.factories import StudentFactory

    intake = AdmissionIntakeFactory(days_per_week=5)
    student = StudentFactory(admission=intake.admission, residential=False)
    BatchEnrollmentFactory(student=student, batch=BatchFactory(monthly_fee="4000.00"))

    response = _client("administration").get(
        f"/api/v1/payments/current-fee/?person={student.person_id}"
    )

    assert response.data["amount"] == "4000.00"


@pytest.mark.django_db
def test_the_admission_quotes_its_own_branchs_admission_fee(seeded_roles):
    from apps.admissions.admission.tests.factories import AdmissionIntakeFactory

    FeeHeadFactory(code="registration", label="Admission Fee", is_mandatory=True)
    branch = BranchFactory(code="BLG")
    FeeStructureFactory(days_per_week=3, admission_fee="5000", monthly_fee="2500")
    FeeStructureFactory(branch=branch, days_per_week=3, admission_fee="4000", monthly_fee="2000")
    intake = AdmissionIntakeFactory(days_per_week=3, branch=branch)

    response = _client("administration").get(f"/api/v1/admissions/{intake.admission_id}/")

    quote = response.data["fee_quote"]
    assert quote["admission_fee"] == "4000.00"
    assert quote["monthly_fee"] == "2000.00"

"""Branch master data and the academy's branches seeded by
seed_direct_admission_masters: Barasat (ACA, default) and Belgharia (ACAI)."""

import pytest
from django.core.management import call_command
from django.db import IntegrityError

from apps.admissions.admission.tests.factories import AdmissionIntakeFactory
from apps.core.models import Branch
from apps.core.tests.factories import BranchFactory


def _seed():
    call_command("seed_direct_admission_masters", stdout=open("/dev/null", "w"))


@pytest.mark.django_db
def test_seed_creates_barasat_as_default_and_belgharia():
    _seed()

    barasat = Branch.objects.get(code="ACA")
    belgharia = Branch.objects.get(code="ACAI")
    assert (barasat.name, barasat.is_default, barasat.is_active) == ("Barasat", True, True)
    assert barasat.contact_number == "8777611088"
    assert (belgharia.name, belgharia.is_default, belgharia.is_active) == (
        "Belgharia",
        False,
        True,
    )


@pytest.mark.django_db
def test_seed_is_idempotent_and_keeps_admin_edits():
    _seed()
    Branch.objects.filter(code="ACA").update(name="Barasat Main", contact_number="9000000000")

    _seed()

    barasat = Branch.objects.get(code="ACA")
    assert Branch.objects.count() == 2
    assert (barasat.name, barasat.contact_number) == ("Barasat Main", "9000000000")


@pytest.mark.django_db
def test_seed_does_not_take_over_an_existing_default():
    other = BranchFactory(code="SL", is_default=True)

    _seed()

    assert Branch.objects.get(code="ACA").is_default is False
    other.refresh_from_db()
    assert other.is_default is True


@pytest.mark.django_db
def test_seed_assigns_branchless_admissions_to_the_default_branch():
    old = AdmissionIntakeFactory(branch=None)
    elsewhere = AdmissionIntakeFactory()

    _seed()

    old.refresh_from_db()
    elsewhere.refresh_from_db()
    assert old.branch.code == "ACA"
    assert elsewhere.branch.code != "ACA"  # an existing choice is never changed


@pytest.mark.django_db
def test_seed_assigns_branchless_batches_to_the_default_branch():
    from apps.academics.batch.tests.factories import BatchFactory

    old = BatchFactory(branch=None)

    _seed()

    old.refresh_from_db()
    assert old.branch.code == "ACA"


@pytest.mark.django_db
def test_only_one_branch_can_be_default():
    BranchFactory(is_default=True)
    with pytest.raises(IntegrityError):
        BranchFactory(is_default=True)

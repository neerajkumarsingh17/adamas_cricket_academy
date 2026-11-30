"""Branch master data and the default 'AU' branch seeded by
seed_direct_admission_masters."""

import pytest
from django.core.management import call_command
from django.db import IntegrityError

from apps.admissions.admission.tests.factories import AdmissionIntakeFactory
from apps.core.models import Branch
from apps.core.tests.factories import BranchFactory


def _seed():
    call_command("seed_direct_admission_masters", stdout=open("/dev/null", "w"))


@pytest.mark.django_db
def test_seed_creates_au_as_the_default_branch():
    _seed()

    au = Branch.objects.get(code="AU")
    assert au.is_default and au.is_active
    assert au.location_name == "Adamas Knowledge City, Barasat"
    assert au.contact_number == "8777611088"


@pytest.mark.django_db
def test_seed_is_idempotent_and_keeps_admin_edits():
    _seed()
    Branch.objects.filter(code="AU").update(name="AU Main Campus", contact_number="9000000000")

    _seed()

    au = Branch.objects.get(code="AU")
    assert Branch.objects.filter(code="AU").count() == 1
    assert (au.name, au.contact_number) == ("AU Main Campus", "9000000000")


@pytest.mark.django_db
def test_seed_does_not_take_over_an_existing_default():
    other = BranchFactory(code="salt-lake", is_default=True)

    _seed()

    assert Branch.objects.get(code="AU").is_default is False
    other.refresh_from_db()
    assert other.is_default is True


@pytest.mark.django_db
def test_seed_assigns_branchless_admissions_to_the_default_branch():
    old = AdmissionIntakeFactory(branch=None)
    elsewhere = AdmissionIntakeFactory()

    _seed()

    old.refresh_from_db()
    elsewhere.refresh_from_db()
    assert old.branch.code == "AU"
    assert elsewhere.branch.code != "AU"  # an existing choice is never changed


@pytest.mark.django_db
def test_seed_assigns_branchless_batches_to_the_default_branch():
    from apps.academics.batch.tests.factories import BatchFactory

    old = BatchFactory(branch=None)

    _seed()

    old.refresh_from_db()
    assert old.branch.code == "AU"


@pytest.mark.django_db
def test_only_one_branch_can_be_default():
    BranchFactory(is_default=True)
    with pytest.raises(IntegrityError):
        BranchFactory(is_default=True)

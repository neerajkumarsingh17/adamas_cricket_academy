"""Student codes: {branch code}{0001}{R|NR}, one counter per branch shared
by residential and non-residential (core.services.numbering.next_student_code)."""

import datetime
import io

import pytest
from django.core.management import call_command
from rest_framework.exceptions import ValidationError

from apps.admissions.admission.tests.factories import AdmissionIntakeFactory
from apps.admissions.student.services import branch_for_admission
from apps.admissions.student.tests.factories import StudentFactory
from apps.core.models import StudentCodeSequence
from apps.core.services.numbering import format_student_code, next_student_code
from apps.core.tests.factories import BranchFactory

# --- Format + counters --- #


def test_format():
    assert format_student_code("AU", 1, residential=False) == "AU0001NR"
    assert format_student_code("AU", 42, residential=True) == "AU0042R"
    assert format_student_code("au", 7, residential=False) == "AU0007NR"
    assert format_student_code("AU", 10000, residential=False) == "AU10000NR"  # grows, no wrap


@pytest.mark.django_db
def test_one_counter_per_branch_shared_by_both_types():
    # The academy's own example: ACA0014NR is followed by ACA0015R.
    aca = BranchFactory(code="ACA")

    codes = [next_student_code(aca, residential=False) for _ in range(14)]
    codes.append(next_student_code(aca, residential=True))
    codes.append(next_student_code(aca, residential=False))

    assert codes[0] == "ACA0001NR"
    assert codes[13] == "ACA0014NR"
    assert codes[14] == "ACA0015R"
    assert codes[15] == "ACA0016NR"
    assert len(set(int(c[3:7]) for c in codes)) == 16  # no number used twice


@pytest.mark.django_db
def test_each_branch_has_its_own_counters():
    au, sl = BranchFactory(code="AU"), BranchFactory(code="SL")

    assert next_student_code(au, residential=False) == "AU0001NR"
    assert next_student_code(sl, residential=False) == "SL0001NR"
    assert next_student_code(au, residential=False) == "AU0002NR"


@pytest.mark.django_db
def test_the_branch_code_is_read_from_the_database():
    au = BranchFactory(code="AU")
    stale = type(au).objects.get(pk=au.pk)  # loaded before the admin edit
    type(au).objects.filter(pk=au.pk).update(code="AUM")  # code changed in admin

    assert next_student_code(stale, residential=False) == "AUM0001NR"


@pytest.mark.django_db
def test_branch_codes_are_stored_upper_case():
    assert BranchFactory(code="slk").code == "SLK"


# --- Which branch a new student is numbered under --- #


@pytest.mark.django_db
def test_direct_admission_uses_the_chosen_branch(default_branch):
    sl = BranchFactory(code="SL")
    intake = AdmissionIntakeFactory(branch=sl)

    assert branch_for_admission(intake.admission) == sl


@pytest.mark.django_db
def test_admission_without_a_branch_uses_the_default(default_branch):
    from apps.admissions.admission.tests.factories import AdmissionFactory

    assert branch_for_admission(AdmissionFactory()) == default_branch


@pytest.mark.django_db
def test_no_default_branch_is_a_clear_error():
    from apps.admissions.admission.tests.factories import AdmissionFactory

    with pytest.raises(ValidationError, match="default branch"):
        branch_for_admission(AdmissionFactory())


# --- Re-numbering existing students --- #


def _renumber(*args):
    out = io.StringIO()
    call_command("renumber_student_codes", *args, stdout=out)
    return out.getvalue()


def _old_student(code, *, residential=False, branch=None, created=None):
    student = StudentFactory(student_code=code, residential=residential)
    if branch is not None:
        AdmissionIntakeFactory(admission=student.admission, branch=branch)
    if created is not None:
        type(student).objects.filter(pk=student.pk).update(created_at=created)
    return student


@pytest.mark.django_db
def test_renumber_preview_changes_nothing(default_branch):
    student = _old_student("ACA/2627/0001")

    output = _renumber()

    student.refresh_from_db()
    assert student.student_code == "ACA/2627/0001"
    assert "ACA/2627/0001  ->  AU0001NR" in output
    assert not StudentCodeSequence.objects.exists()


@pytest.mark.django_db
def test_renumber_applies_oldest_first_per_branch_and_type(default_branch):
    sl = BranchFactory(code="SL")
    day = datetime.datetime(2026, 5, 1, tzinfo=datetime.UTC)
    second = _old_student("ACA/2627/0002", created=day + datetime.timedelta(days=1))
    first = _old_student("ACA/2627/0001", created=day)
    hostel = _old_student(
        "ACA/2627/0003", residential=True, created=day + datetime.timedelta(days=2)
    )
    at_sl = _old_student("ACA/2627/0004", branch=sl, created=day + datetime.timedelta(days=3))

    _renumber("--apply")

    for s in (first, second, hostel, at_sl):
        s.refresh_from_db()
    assert first.student_code == "AU0001NR"
    assert second.student_code == "AU0002NR"
    assert hostel.student_code == "AU0003R"  # same counter as NR
    assert at_sl.student_code == "SL0001NR"
    # New approvals carry straight on from the re-numbered students.
    assert next_student_code(default_branch, residential=False) == "AU0004NR"


@pytest.mark.django_db
def test_renumber_is_safe_to_run_again(default_branch):
    student = _old_student("ACA/2627/0001")
    already_new = StudentFactory(student_code="AU0050NR")

    _renumber("--apply")
    output = _renumber("--apply")

    student.refresh_from_db()
    already_new.refresh_from_db()
    assert student.student_code == "AU0001NR"
    assert already_new.student_code == "AU0050NR"  # new-format codes are never touched
    assert "nothing to do" in output

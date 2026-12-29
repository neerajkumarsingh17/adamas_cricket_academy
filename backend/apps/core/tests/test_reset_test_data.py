"""reset_test_data: guards and what it deletes vs keeps."""

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from apps.admissions.student.models import Student
from apps.admissions.student.tests.factories import StudentFactory
from apps.iam.models import User
from apps.iam.services import get_or_create_user_for_person
from apps.people.models import Staff
from apps.people.tests.factories import PersonFactory, StaffFactory


def _db_name() -> str:
    return connection.settings_dict["NAME"]


@pytest.mark.django_db
def test_refuses_production_settings(settings):
    settings.SETTINGS_MODULE = "config.settings.prod"

    with pytest.raises(CommandError, match="development/testing only"):
        call_command("reset_test_data")


@pytest.mark.django_db
def test_dry_run_changes_nothing(seeded_roles):
    StudentFactory()

    call_command("reset_test_data")

    assert Student.objects.count() == 1


@pytest.mark.django_db
def test_wrong_database_name_changes_nothing(seeded_roles):
    StudentFactory()

    with pytest.raises(CommandError, match="database name"):
        call_command("reset_test_data", confirm="not-this-db")

    assert Student.objects.count() == 1


@pytest.mark.django_db
def test_deletes_students_and_portal_logins_but_keeps_staff(seeded_roles):
    student = StudentFactory()
    student_login, _ = get_or_create_user_for_person(student.person, role_code="student")
    staff = StaffFactory()
    staff_login, _ = get_or_create_user_for_person(
        PersonFactory(mobile="+919811100009"), role_code="administration"
    )

    call_command("reset_test_data", confirm=_db_name())

    assert not Student.objects.exists()
    assert not User.objects.filter(pk=student_login.pk).exists()
    assert User.objects.filter(pk=staff_login.pk, is_active=True).exists()
    assert Staff.objects.filter(pk=staff.pk).exists()

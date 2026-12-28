"""One active login per mobile number (people.services.mobile_has_other_login).

OTP login resolves a mobile to exactly one active User; a second active
login on the same number would lock both people out. Person.mobile itself
may still be shared by people without a login (a child registered on the
guardian's phone)."""

import datetime

import pytest
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.admissions.student.tests.factories import StudentFactory
from apps.iam.models import Role, UserRole
from apps.people.tests.factories import PersonFactory

from .factories import UserFactory

TAKEN = "+919876500001"


def _login_on(mobile: str):
    return UserFactory(person=PersonFactory(mobile=mobile))


@pytest.mark.django_db
def test_people_without_a_login_can_share_a_family_phone():
    parent = PersonFactory(mobile=TAKEN)
    child = PersonFactory(mobile=TAKEN)

    child.first_name = "Renamed"
    child.save()  # no error

    assert parent.mobile == child.mobile


@pytest.mark.django_db
def test_a_person_with_a_login_cannot_take_another_logins_number():
    _login_on(TAKEN)
    other = _login_on("+919876500002").person

    other.mobile = TAKEN
    with pytest.raises(ValidationError):
        other.save()


@pytest.mark.django_db
def test_a_person_without_a_login_may_take_a_logins_number():
    _login_on(TAKEN)
    child = PersonFactory(mobile="+919876500003")

    child.mobile = TAKEN
    child.save()  # no error — only logins must be distinct


@pytest.mark.django_db
def test_a_second_active_login_on_the_same_number_is_refused():
    _login_on(TAKEN)
    sibling = PersonFactory(mobile=TAKEN)

    with pytest.raises(ValidationError):
        UserFactory(person=sibling)


@pytest.mark.django_db
def test_reactivating_a_login_whose_number_was_taken_meanwhile_is_refused():
    dormant = UserFactory(person=PersonFactory(mobile=TAKEN), is_active=False)
    _login_on(TAKEN)

    dormant.is_active = True
    with pytest.raises(ValidationError):
        dormant.save()


@pytest.mark.django_db
def test_saving_a_person_without_changing_the_mobile_runs_no_uniqueness_query():
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    person = _login_on(TAKEN).person
    person = type(person).objects.get(pk=person.pk)  # fresh load, like a view
    person.first_name = "Renamed"

    with CaptureQueriesContext(connection) as ctx:
        person.save()

    assert not any("iam_user" in q["sql"] for q in ctx.captured_queries)


@pytest.mark.django_db
def test_recording_a_login_time_is_never_blocked():
    """last_login_at is saved on every OTP login — it must not re-run the
    uniqueness query (or fail on legacy data)."""
    user = _login_on(TAKEN)
    user.last_login_at = datetime.datetime.now(datetime.UTC)

    user.save(update_fields=["last_login_at"])


@pytest.mark.django_db
def test_granting_a_student_login_on_a_taken_number_is_400_and_changes_nothing(seeded_roles):
    admin = UserFactory(person=PersonFactory())
    UserRole.objects.create(
        user=admin,
        role=Role.objects.get(code="administration"),
        valid_from=datetime.date(2020, 1, 1),
    )
    _login_on(TAKEN)
    student = StudentFactory()
    before = student.person.mobile
    client = APIClient()
    client.force_authenticate(admin)

    response = client.post(
        f"/api/v1/students/{student.id}/login-access/", {"mobile": TAKEN}, format="json"
    )

    assert response.status_code == 400
    assert "mobile" in response.data["field_errors"]
    student.person.refresh_from_db()
    assert student.person.mobile == before  # rolled back, not half-applied

import datetime
import threading

import pytest
from django.db import connections
from django.utils import timezone
from rest_framework.test import APIClient

from apps.admissions.student.tests.factories import StudentFactory
from apps.core.tests.factories import AgeCategoryFactory, BranchFactory, VenueFactory
from apps.iam.models import Role, UserRole
from apps.iam.tests.factories import UserFactory

from .factories import BatchEnrollmentFactory, BatchFactory, CoachFactory, TrainingSessionFactory


def _user_with_role(role_code: str):
    user = UserFactory()
    UserRole.objects.create(
        user=user, role=Role.objects.get(code=role_code), valid_from=datetime.date(2020, 1, 1)
    )
    return user


@pytest.fixture
def api_client():
    return APIClient()


@pytest.mark.django_db
def test_enrolling_into_a_full_batch_returns_batch_full(api_client, seeded_roles):
    user = _user_with_role("administration")
    batch = BatchFactory(capacity=1)
    BatchEnrollmentFactory(batch=batch, is_active=True)
    student = StudentFactory()
    api_client.force_authenticate(user)

    response = api_client.post(
        f"/api/v1/batches/{batch.id}/enrol/",
        {"student": str(student.id), "from_date": "2026-04-01"},
    )

    assert response.status_code == 409
    assert response.data["code"] == "batch_full"


@pytest.mark.django_db
def test_batch_list_reports_seats_used_vs_capacity(api_client, seeded_roles):
    user = _user_with_role("administration")
    batch = BatchFactory(capacity=25)
    BatchEnrollmentFactory(batch=batch, is_active=True)
    BatchEnrollmentFactory(batch=batch, is_active=False)  # must not count
    api_client.force_authenticate(user)

    response = api_client.get("/api/v1/batches/")

    row = next(r for r in response.data["results"] if r["id"] == str(batch.id))
    assert row["enrolled_count"] == 1
    assert row["seats_available"] == 24


@pytest.mark.django_db
def test_enrollments_filter_by_batch_and_active(api_client, seeded_roles):
    user = _user_with_role("administration")
    batch = BatchFactory()
    active = BatchEnrollmentFactory(batch=batch, is_active=True)
    BatchEnrollmentFactory(batch=batch, is_active=False)
    BatchEnrollmentFactory(is_active=True)  # another batch
    api_client.force_authenticate(user)

    response = api_client.get(f"/api/v1/enrollments/?batch={batch.id}&is_active=true")

    assert response.status_code == 200
    assert [r["id"] for r in response.data["results"]] == [str(active.id)]


def _create_payload(**overrides):
    payload = {
        "name": "U-14 Evening",
        "branch": str(BranchFactory().id),
        "age_category": str(AgeCategoryFactory().id),
        "coach": str(CoachFactory().id),
        "venue": str(VenueFactory().id),
        "capacity": 20,
        "weekdays": "1,3,5",
        "start_time": "16:00:00",
        "end_time": "18:00:00",
        "batch_type": "non_residential",
        "session": "evening",
        "monthly_fee": "3500.00",
        "is_active": True,
    }
    payload.update(overrides)
    return payload


@pytest.mark.django_db
def test_administration_can_create_a_batch(api_client, seeded_roles):
    user = _user_with_role("administration")
    api_client.force_authenticate(user)

    response = api_client.post("/api/v1/batches/", _create_payload(), format="json")

    assert response.status_code == 201
    assert response.data["name"] == "U-14 Evening"
    assert response.data["seats_available"] == 20
    assert response.data["monthly_fee"] == "3500.00"
    assert response.data["batch_type"] == "non_residential"
    assert response.data["session"] == "evening"
    assert response.data["needs_attendance"] is True


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["monthly_fee", "batch_type", "session"])
def test_monthly_fee_type_and_session_are_required(api_client, seeded_roles, field):
    user = _user_with_role("administration")
    api_client.force_authenticate(user)
    payload = _create_payload()
    del payload[field]

    response = api_client.post("/api/v1/batches/", payload, format="json")

    assert response.status_code == 400
    assert field in response.data["field_errors"]


@pytest.mark.django_db
def test_a_residential_batch_needs_only_the_one_monthly_fee(api_client, seeded_roles):
    user = _user_with_role("administration")
    api_client.force_authenticate(user)

    response = api_client.post(
        "/api/v1/batches/",
        _create_payload(batch_type="residential", monthly_fee="12000.00"),
        format="json",
    )

    assert response.status_code == 201, response.data
    assert response.data["needs_attendance"] is False


@pytest.mark.django_db
def test_same_branch_type_session_and_name_is_refused_case_insensitively(api_client, seeded_roles):
    user = _user_with_role("administration")
    api_client.force_authenticate(user)
    first = _create_payload(name="Morning A", session="morning")
    assert api_client.post("/api/v1/batches/", first, format="json").status_code == 201

    clash = {**first, "name": "morning a"}
    response = api_client.post("/api/v1/batches/", clash, format="json")

    assert response.status_code == 400
    assert "name" in response.data["field_errors"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change",
    [{"session": "evening"}, {"batch_type": "residential"}, {"name": "Morning B"}],
)
def test_changing_session_type_or_name_makes_it_a_different_batch(api_client, seeded_roles, change):
    user = _user_with_role("administration")
    api_client.force_authenticate(user)
    first = _create_payload(name="Morning A", session="morning")
    api_client.post("/api/v1/batches/", first, format="json")

    response = api_client.post("/api/v1/batches/", {**first, **change}, format="json")

    assert response.status_code == 201, response.data


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["monthly_fee"])
@pytest.mark.parametrize("value", ["-100.00", "0.00", "0"])
def test_creating_a_batch_with_a_non_positive_fee_is_refused(
    api_client, seeded_roles, field, value
):
    user = _user_with_role("administration")
    api_client.force_authenticate(user)
    payload = _create_payload(**{field: value})

    response = api_client.post("/api/v1/batches/", payload, format="json")

    assert response.status_code == 400
    assert field in response.data["field_errors"]


@pytest.mark.django_db
@pytest.mark.parametrize("role_code", ["sports_ops", "coach"])
def test_other_roles_cannot_create_a_batch(api_client, seeded_roles, role_code):
    user = _user_with_role(role_code)
    api_client.force_authenticate(user)

    response = api_client.post("/api/v1/batches/", _create_payload(), format="json")

    assert response.status_code == 403


@pytest.mark.django_db
def test_administration_can_edit_a_batch_with_no_sessions_yet(api_client, seeded_roles):
    user = _user_with_role("administration")
    batch = BatchFactory(name="Old name")
    api_client.force_authenticate(user)

    response = api_client.patch(f"/api/v1/batches/{batch.id}/", {"name": "New name"}, format="json")

    assert response.status_code == 200
    assert response.data["name"] == "New name"


@pytest.mark.django_db
def test_editing_a_started_batch_is_refused(api_client, seeded_roles):
    user = _user_with_role("administration")
    batch = BatchFactory()
    TrainingSessionFactory(batch=batch, date=timezone.localdate() - datetime.timedelta(days=1))
    api_client.force_authenticate(user)

    response = api_client.patch(f"/api/v1/batches/{batch.id}/", {"name": "New name"}, format="json")

    assert response.status_code == 409
    assert response.data["code"] == "batch_already_started"


@pytest.mark.django_db
def test_administration_can_delete_an_empty_batch(api_client, seeded_roles):
    user = _user_with_role("administration")
    batch = BatchFactory()
    TrainingSessionFactory(batch=batch, date=timezone.localdate() + datetime.timedelta(days=7))
    api_client.force_authenticate(user)

    response = api_client.delete(f"/api/v1/batches/{batch.id}/")

    assert response.status_code == 204


@pytest.mark.django_db
def test_deleting_a_batch_with_enrollments_is_refused(api_client, seeded_roles):
    user = _user_with_role("administration")
    batch = BatchFactory()
    BatchEnrollmentFactory(batch=batch, is_active=True)
    api_client.force_authenticate(user)

    response = api_client.delete(f"/api/v1/batches/{batch.id}/")

    assert response.status_code == 409
    assert response.data["code"] == "batch_has_enrollments"


@pytest.mark.django_db
def test_coach_list_is_readable_by_any_authenticated_role(api_client, seeded_roles):
    user = _user_with_role("coach")
    coach = CoachFactory()
    api_client.force_authenticate(user)

    response = api_client.get("/api/v1/coaches/")

    assert response.status_code == 200
    assert str(coach.id) in [c["id"] for c in response.data["results"]]


@pytest.mark.django_db(transaction=True)
def test_concurrent_enrolments_at_capacity_only_one_succeeds(seeded_roles):
    """The whole reason enrol() takes select_for_update on the batch: two
    admins both reading "0 of 1 used" and both writing is exactly how a
    1-seat batch would end up with 2 active enrolments without the lock.
    """
    from apps.academics.batch import services

    batch = BatchFactory(capacity=1)
    students = [StudentFactory(), StudentFactory()]
    outcomes: list[str] = []

    def attempt(student):
        try:
            services.enrol(student, batch, from_date=datetime.date(2026, 4, 1))
            outcomes.append("ok")
        except services.BatchFull:
            outcomes.append("full")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=attempt, args=(s,)) for s in students]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert outcomes.count("ok") == 1
    assert outcomes.count("full") == 1
    assert batch.enrollments.filter(is_active=True).count() == 1


@pytest.mark.django_db
def test_session_list_orders_soonest_session_first(api_client, seeded_roles):
    """UpcomingSessionPagination overrides the `-created_at` cursor
    default — without it this list comes back in creation order, not
    schedule order, which is the wrong axis for a training calendar.
    """
    user = _user_with_role("administration")
    today = timezone.localdate()
    # Created out of date order, on purpose, so a pass here can't be
    # explained by creation order happening to already match.
    middle = TrainingSessionFactory(date=today + datetime.timedelta(days=7))
    soonest = TrainingSessionFactory(date=today + datetime.timedelta(days=1))
    latest = TrainingSessionFactory(date=today + datetime.timedelta(days=14))
    api_client.force_authenticate(user)

    response = api_client.get("/api/v1/sessions/")

    assert response.status_code == 200
    assert [r["id"] for r in response.data["results"]] == [
        str(soonest.id),
        str(middle.id),
        str(latest.id),
    ]


# --- Branch --- #


@pytest.mark.django_db
def test_a_new_batch_records_its_branch(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))
    branch = BranchFactory(code="AU", name="AU")

    response = api_client.post(
        "/api/v1/batches/", _create_payload(branch=str(branch.id)), format="json"
    )

    assert response.status_code == 201, response.data
    assert str(response.data["branch"]) == str(branch.id)
    assert response.data["branch_name"] == "AU"


@pytest.mark.django_db
def test_a_new_batch_requires_a_branch(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))
    payload = _create_payload()
    del payload["branch"]

    response = api_client.post("/api/v1/batches/", payload, format="json")

    assert response.status_code == 400
    assert "branch" in response.data["field_errors"]


@pytest.mark.django_db
def test_a_batch_cannot_be_put_at_an_inactive_branch(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))

    response = api_client.post(
        "/api/v1/batches/",
        _create_payload(branch=str(BranchFactory(is_active=False).id)),
        format="json",
    )

    assert response.status_code == 400
    assert "branch" in response.data["field_errors"]


@pytest.mark.django_db
def test_editing_a_batch_can_change_but_not_clear_its_branch(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))
    batch = BatchFactory()
    other = BranchFactory(name="Salt Lake")

    moved = api_client.patch(
        f"/api/v1/batches/{batch.id}/", {"branch": str(other.id)}, format="json"
    )
    cleared = api_client.patch(f"/api/v1/batches/{batch.id}/", {"branch": None}, format="json")

    assert moved.status_code == 200, moved.data
    assert moved.data["branch_name"] == "Salt Lake"
    assert cleared.status_code == 400


@pytest.mark.django_db
def test_master_branches_lists_active_branches_default_first(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))
    BranchFactory(code="zeta", name="Zeta")
    BranchFactory(code="AU", name="AU", is_default=True)
    BranchFactory(code="closed", name="Closed", is_active=False)

    response = api_client.get("/api/v1/master/branches/")

    assert response.status_code == 200
    assert [b["name"] for b in response.data] == ["AU", "Zeta"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "batch_type,residential", [("residential", False), ("non_residential", True)]
)
def test_a_student_can_only_join_a_batch_of_their_own_type(
    api_client, seeded_roles, batch_type, residential
):
    api_client.force_authenticate(_user_with_role("administration"))
    batch = BatchFactory(batch_type=batch_type)
    student = StudentFactory(residential=residential)

    response = api_client.post(
        f"/api/v1/batches/{batch.id}/enrol/",
        {"student": str(student.id), "from_date": "2026-04-01"},
    )

    assert response.status_code == 409
    assert response.data["code"] == "batch_type_mismatch"


@pytest.mark.django_db
def test_a_residential_student_joins_a_residential_batch(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))
    batch = BatchFactory(batch_type="residential")
    student = StudentFactory(residential=True)

    response = api_client.post(
        f"/api/v1/batches/{batch.id}/enrol/",
        {"student": str(student.id), "from_date": "2026-04-01"},
    )

    assert response.status_code == 201, response.data


@pytest.mark.django_db
def test_a_batch_with_students_cannot_switch_type(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))
    batch = BatchFactory(batch_type="non_residential")
    BatchEnrollmentFactory(batch=batch, student=StudentFactory(residential=False))

    response = api_client.patch(
        f"/api/v1/batches/{batch.id}/", {"batch_type": "residential"}, format="json"
    )

    assert response.status_code in (400, 409)


@pytest.mark.django_db
def test_residential_batches_take_no_attendance(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))
    residential = TrainingSessionFactory(batch=BatchFactory(batch_type="residential"))
    day = TrainingSessionFactory(batch=BatchFactory(batch_type="non_residential"))

    assert api_client.get(f"/api/v1/sessions/{residential.id}/roster/").status_code == 404
    assert api_client.get(f"/api/v1/sessions/{day.id}/roster/").status_code == 200
    report = api_client.get(f"/api/v1/batches/{residential.batch_id}/attendance-report/")
    assert report.status_code == 404


def _fee_suggestion(api_client, **params):
    from urllib.parse import urlencode

    return api_client.get(f"/api/v1/batches/fee-suggestion/?{urlencode(params)}")


@pytest.mark.django_db
def test_fee_suggestion_uses_the_branch_chart_package_for_the_weekdays(api_client, seeded_roles):
    from apps.core.tests.factories import FeeStructureFactory

    api_client.force_authenticate(_user_with_role("administration"))
    branch = BranchFactory()
    FeeStructureFactory(branch=None, days_per_week=3, monthly_fee="3000.00")
    FeeStructureFactory(branch=branch, days_per_week=3, monthly_fee="3300.00")
    FeeStructureFactory(branch=branch, days_per_week=5, monthly_fee="4500.00")

    response = _fee_suggestion(
        api_client, branch=branch.id, batch_type="non_residential", weekdays="1,3,5"
    )

    assert response.status_code == 200, response.data
    assert response.data["monthly_fee"] == "3300.00"
    assert response.data["days_per_week"] == 3
    assert branch.name in response.data["fee_source"]


@pytest.mark.django_db
def test_fee_suggestion_for_residential_ignores_weekdays(api_client, seeded_roles):
    from apps.core.tests.factories import FeeStructureFactory

    api_client.force_authenticate(_user_with_role("administration"))
    branch = BranchFactory()
    FeeStructureFactory(
        branch=branch, seat_type="residential", days_per_week=None, monthly_fee="12000.00"
    )

    response = _fee_suggestion(
        api_client, branch=branch.id, batch_type="residential", weekdays="1,2"
    )

    assert response.data["monthly_fee"] == "12000.00"
    assert response.data["days_per_week"] is None


@pytest.mark.django_db
def test_fee_suggestion_is_null_when_the_chart_has_no_row(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))

    response = _fee_suggestion(
        api_client, branch=BranchFactory().id, batch_type="non_residential", weekdays="1"
    )

    assert response.status_code == 200
    assert response.data["monthly_fee"] is None


@pytest.mark.django_db
def test_fee_suggestion_rejects_a_bad_query(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("administration"))

    response = _fee_suggestion(api_client, branch=BranchFactory().id, batch_type="hostel")

    assert response.status_code == 400


@pytest.mark.django_db
def test_fee_suggestion_is_refused_without_batch_admin_view(api_client, seeded_roles):
    api_client.force_authenticate(_user_with_role("student"))

    response = _fee_suggestion(
        api_client, branch=BranchFactory().id, batch_type="non_residential", weekdays="1"
    )

    assert response.status_code == 403

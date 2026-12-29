"""Attendance isn't taken for residential students
(services.attendance_not_required)."""

import datetime

import pytest

from apps.academics.batch.tests.factories import BatchEnrollmentFactory, TrainingSessionFactory
from apps.admissions.student.tests.factories import StudentFactory
from apps.iam.tests.factories import UserFactory

from .. import services
from ..models import Attendance, Status
from .factories import AttendanceFactory


def _batch_with_both():
    session = TrainingSessionFactory()
    day_scholar = StudentFactory(residential=False)
    boarder = StudentFactory(residential=True)
    for student in (day_scholar, boarder):
        BatchEnrollmentFactory(student=student, batch=session.batch, from_date=session.date)
    return session, day_scholar, boarder


@pytest.mark.django_db
def test_the_roster_leaves_out_residential_students():
    session, day_scholar, _ = _batch_with_both()

    ids = [s["student_id"] for s in services.roster(session)["students"]]

    assert ids == [str(day_scholar.id)]


@pytest.mark.django_db
def test_a_residential_student_cannot_be_marked_and_the_others_still_are():
    session, day_scholar, boarder = _batch_with_both()

    results = services.mark_bulk(
        session,
        [
            {"student": str(boarder.id), "status": Status.PRESENT},
            {"student": str(day_scholar.id), "status": Status.PRESENT},
        ],
        UserFactory(),
    )

    assert results[0]["ok"] is False
    assert "residential" in results[0]["error"]
    assert results[1]["ok"] is True
    assert not Attendance.objects.filter(student=boarder).exists()


@pytest.mark.django_db
def test_the_monthly_report_has_no_row_for_a_residential_student():
    session, day_scholar, _ = _batch_with_both()

    report = services.monthly_report(session.batch, session.date.replace(day=1))

    assert [r["student_id"] for r in report["rows"]] == [str(day_scholar.id)]


@pytest.mark.django_db
def test_a_residential_student_has_no_attendance_percentage_even_with_old_marks():
    """Marks from before the student moved into the hostel don't produce
    a percentage either."""
    student = StudentFactory(residential=False)
    date = datetime.date(2026, 1, 5)
    AttendanceFactory(
        session=TrainingSessionFactory(date=date, is_conducted=True),
        student=student,
        status=Status.ABSENT,
    )
    assert services.attendance_percentage(student, date, date) == 0

    student.residential = True
    student.save(update_fields=["residential"])

    assert services.attendance_percentage(student, date, date) is None


@pytest.mark.django_db
def test_a_student_who_leaves_the_hostel_is_back_on_the_roster():
    session, _, boarder = _batch_with_both()
    boarder.residential = False
    boarder.save(update_fields=["residential"])

    ids = {s["student_id"] for s in services.roster(session)["students"]}

    assert str(boarder.id) in ids

"""docs/00-project-structure.md's academics/batch app (M08). Coach and
TrainingSession live here too, alongside Batch/BatchEnrollment — a
deliberate fold of the doc's original three-app sketch (batch/, training/,
coach/) into this one app, per the actual build instruction.
"""

from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Lower

from apps.admissions.student.models import Student
from apps.core.models import AgeCategory, AuditedModel, TrainingType, Venue
from apps.people.models import Staff


class Coach(AuditedModel):
    """A Staff member's coaching-specific attributes. Deliberately no
    name/mobile/any identity field here (CLAUDE.md rule 2, "enter once")
    — `staff.person` already has all of that.
    """

    staff = models.OneToOneField(Staff, on_delete=models.CASCADE, related_name="coach")
    specialisation = models.CharField(max_length=100, blank=True)
    qualification = models.CharField(max_length=150, blank=True)
    experience_years = models.PositiveSmallIntegerField(default=0)
    is_available = models.BooleanField(default=True)

    def __str__(self) -> str:
        return str(self.staff)


class BatchType(models.TextChoices):
    """Who the batch is for. A student is only ever enrolled in a batch of
    their own type (Student.residential) — batch.services.enrol."""

    RESIDENTIAL = "residential", "Residential"
    NON_RESIDENTIAL = "non_residential", "Non-Residential"


class BatchSession(models.TextChoices):
    MORNING = "morning", "Morning"
    EVENING = "evening", "Evening"


class Batch(AuditedModel):
    name = models.CharField(max_length=100)
    # The branch this batch trains at. Nullable only for batches created
    # before branches existed (seed_direct_admission_masters assigns those
    # to the default branch); BatchWriteSerializer requires it.
    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, null=True, blank=True, related_name="batches"
    )
    age_category = models.ForeignKey(AgeCategory, on_delete=models.PROTECT, related_name="batches")
    coach = models.ForeignKey(Coach, on_delete=models.PROTECT, related_name="batches")
    venue = models.ForeignKey(Venue, on_delete=models.PROTECT, related_name="batches")
    capacity = models.PositiveSmallIntegerField()
    # Comma-separated ISO weekday numbers (1=Monday .. 7=Sunday), e.g.
    # "1,3,5" — a plain CSV field per spec, not a relation or JSON column.
    weekdays = models.CharField(max_length=20)
    start_time = models.TimeField()
    end_time = models.TimeField()
    batch_type = models.CharField(max_length=20, choices=BatchType.choices)
    session = models.CharField(max_length=10, choices=BatchSession.choices)
    # The one monthly fee for this batch — residential or non-residential
    # per batch_type, since only one kind of student is ever enrolled
    # (replaced the old monthly_fee + residential_monthly_fee pair).
    monthly_fee = models.DecimalField(
        max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            # branch + type + session + name (case-insensitive): "Morning A"
            # and "morning a" at the same branch/type/session are one batch.
            models.UniqueConstraint(
                "branch",
                "batch_type",
                "session",
                Lower("name"),
                name="unique_batch_branch_type_session_name",
            )
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def needs_attendance(self) -> bool:
        """Academy rule: Non-Residential batches take attendance; Residential
        batches don't (excluded from marking and reports)."""
        return self.batch_type == BatchType.NON_RESIDENTIAL


class BatchEnrollment(AuditedModel):
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="batch_enrollments")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="enrollments")
    from_date = models.DateField()
    to_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            # A database constraint, not an if-check — two active
            # enrolments for the same student means two monthly fees.
            models.UniqueConstraint(
                fields=["student"],
                condition=models.Q(is_active=True),
                name="unique_active_enrollment_per_student",
            ),
        ]
        indexes = [
            models.Index(fields=["created_at"], name="enrollment_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.student} in {self.batch}"


class TrainingSession(AuditedModel):
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="sessions")
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    # May differ from batch.coach — a substitute taking this one session.
    coach = models.ForeignKey(Coach, on_delete=models.PROTECT, related_name="sessions_conducted")
    # FK to core.TrainingType (master data, already seeded with Batting/
    # Bowling/Fielding/Fitness & Conditioning/Match Practice) rather than
    # a hardcoded TextChoices field, per CLAUDE.md rule 3 — a training
    # type is exactly the kind of thing a Head Coach adds without a
    # release, same reasoning as AssessmentCriterion.
    #
    # Nullable: services.generate_sessions() creates placeholder rows for
    # a batch's regular weekly slots before anyone has decided that day's
    # lesson focus — a coach sets this when actually planning the session.
    training_type = models.ForeignKey(
        TrainingType, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    objective = models.TextField(blank=True)
    is_conducted = models.BooleanField(default=False)
    cancel_reason = models.TextField(blank=True)
    report = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "date"], name="unique_batch_date_session"),
        ]
        indexes = [
            # UpcomingSessionPagination orders by date, start_time.
            models.Index(fields=["date", "start_time"], name="session_date_start_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.batch} — {self.date}"

"""docs/01-data-model.md section 4, Master data (plus DocumentType and
AssessmentCriterion, which the doc defines elsewhere but which
docs/02-api-spec.md groups under the same /master/ endpoints, and
docs/01 section 5 explicitly labels AssessmentCriterion "(master data)").

All editable through Django admin by Administration. Nothing on this list
may ever be hardcoded elsewhere in the codebase — code that needs "the
enquiry sources" or "the document types" queries these tables.
"""

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models

from .base import AuditedModel


class Programme(AuditedModel):
    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class AgeCategory(AuditedModel):
    """min_age/max_age in completed years; as_on_date_rule is the yearly
    cutoff used to compute a player's age for category purposes, stored as
    "MM-DD" (e.g. "09-01" for September 1st) rather than a fixed date,
    since the same cutoff recurs every season.
    """

    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    min_age = models.PositiveSmallIntegerField()
    max_age = models.PositiveSmallIntegerField()
    as_on_date_rule = models.CharField(max_length=5, help_text='Cutoff as "MM-DD", e.g. "09-01".')
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class Venue(AuditedModel):
    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    address = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class Building(AuditedModel):
    """Hostel building master data (docs/00-project-structure.md's
    operations/residential app, M27) — same shape as Venue, edited only
    through Django admin like every other master-data model here until a
    real RBAC-gated write endpoint is needed. `apps.admissions.student.
    Student.building` FKs here for a residential student's room
    assignment.
    """

    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    address = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class Branch(AuditedModel):
    """An academy branch (centre) — every direct admission is made at one
    (AdmissionIntake.branch). Master data: added and edited from Django
    admin only. A branch shows up for new admissions once it is active and
    its `active_from` date has arrived; the `is_default` one is
    pre-selected in the wizard.
    """

    # Embedded in every student code (AU0001NR) — so short, letters and
    # digits only; stored upper-case (save()).
    code = models.CharField(
        max_length=10,
        unique=True,
        validators=[
            RegexValidator(r"^[A-Za-z0-9]+$", "Letters and digits only, e.g. AU."),
        ],
        help_text="Short code used in student IDs, e.g. AU → AU0001NR. Letters and digits only.",
    )
    name = models.CharField(max_length=120)
    location_name = models.CharField(max_length=120, blank=True)
    address = models.TextField(blank=True)
    contact_number = models.CharField(max_length=16, blank=True)
    description = models.TextField(blank=True)
    active_from = models.DateField(help_text="First date admissions can be made at this branch.")
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(
        default=False, help_text="Pre-selected for new admissions. Only one branch can be default."
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "branches"
        constraints = [
            models.UniqueConstraint(
                fields=["is_default"],
                condition=models.Q(is_default=True),
                name="single_default_branch",
            ),
        ]

    def save(self, *args, **kwargs):
        self.code = self.code.upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class StudentCodeSequence(models.Model):
    """The last student number issued at a branch — student codes are
    {branch}{0001}{R|NR}, one counter per branch shared by residential and
    non-residential students (ACA0014NR, then ACA0015R). Advanced only by
    core.services.numbering.next_student_code(), under a row lock, so two
    approvals at once can never get the same number.
    """

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["branch"], name="unique_student_code_sequence"),
        ]

    def __str__(self) -> str:
        return f"{self.branch.code}: {self.last_number}"


class Season(AuditedModel):
    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    start_date = models.DateField()
    end_date = models.DateField()
    # The direct-admission intake snapshots AgeCategory against this date
    # (core.services.age.category_for), not against AgeCategory's own
    # recurring "MM-DD" as_on_date_rule — a seat is sold against a specific
    # season's cutoff, and that has to stay fixed even if a future season
    # later moves its own cutoff to a different day.
    age_cutoff_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class EnquirySource(AuditedModel):
    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class TrainingType(AuditedModel):
    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class DocumentApplicability(models.TextChoices):
    PERSON = "person", "Person"
    STUDENT = "student", "Student"
    STAFF = "staff", "Staff"
    ADMISSION = "admission", "Admission"


class DocumentRequiredStage(models.TextChoices):
    """When a document is chased, for the direct-admission wizard's three
    document fieldsets — orthogonal to `applies_to` (which owner kind a
    type is for) and to the pre-existing `is_mandatory_default`. Blank for
    every DocumentType this doesn't apply to (person/student/staff types
    predating this feature).
    """

    AT_ADMISSION = "at_admission", "At admission"
    BEFORE_FIRST_SESSION = "before_first_session", "Before first session"
    PROFILE_COMPLETION = "profile_completion", "Profile completion"


class DocumentType(AuditedModel):
    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    is_mandatory_default = models.BooleanField(default=False)
    has_expiry = models.BooleanField(default=False)
    applies_to = models.CharField(max_length=10, choices=DocumentApplicability.choices)
    required_stage = models.CharField(
        max_length=20, choices=DocumentRequiredStage.choices, blank=True
    )

    def __str__(self) -> str:
        return self.name


class AssessmentCriterionGroup(models.TextChoices):
    BATTING = "batting", "Batting"
    BOWLING = "bowling", "Bowling"
    FIELDING = "fielding", "Fielding"
    WICKETKEEPING = "wicketkeeping", "Wicketkeeping"
    FITNESS = "fitness", "Fitness"
    GAME_AWARENESS = "game_awareness", "Game Awareness"
    DISCIPLINE = "discipline", "Discipline"
    ATTITUDE = "attitude", "Attitude"
    POTENTIAL = "potential", "Potential"


class AssessmentCriterion(AuditedModel):
    """The nine SOP §8 dimensions are seed data, not model fields — the
    Head Coach changes them without a release (docs/01-data-model.md
    section 5).
    """

    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    group = models.CharField(max_length=20, choices=AssessmentCriterionGroup.choices)
    scale_min = models.DecimalField(max_digits=5, decimal_places=2)
    scale_max = models.DecimalField(max_digits=5, decimal_places=2)
    weight = models.DecimalField(max_digits=5, decimal_places=2, default=1)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class FeeApplicability(models.TextChoices):
    RESIDENTIAL = "residential", "Residential"
    NON_RESIDENTIAL = "non_residential", "Non-residential"
    BOTH = "both", "Both"


class FeeHead(AuditedModel):
    """The direct-admission wizard renders its fee-collection fieldset from
    this table, one number input per row — never a hardcoded list, so
    adding or retiring a fee head changes the form without a release.
    """

    code = models.SlugField(max_length=50, unique=True)
    label = models.CharField(max_length=100)
    is_mandatory = models.BooleanField(default=False)
    display_order = models.PositiveSmallIntegerField(default=0)
    applies_to = models.CharField(
        max_length=16, choices=FeeApplicability.choices, default=FeeApplicability.BOTH
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "code"]

    def __str__(self) -> str:
        return self.label


class PaymentType(AuditedModel):
    """What a Payment (apps.finance.payment) is for — "Admission Fee",
    "Monthly Coaching Fee", and any future category (kit, tournament,
    hostel...). Master data (CLAUDE.md: never hardcode a fee requirement)
    so a new category is one admin row, never a new table or screen.
    `is_recurring` gates whether Payment.billing_period is required — see
    that model's own clean().
    """

    code = models.SlugField(max_length=50, unique=True)
    label = models.CharField(max_length=100)
    is_recurring = models.BooleanField(default=False)
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "code"]

    def __str__(self) -> str:
        return self.label


class SeatType(models.TextChoices):
    # Same values as admissions' AdmissionCategory (core can't import it).
    RESIDENTIAL = "residential", "Residential"
    NON_RESIDENTIAL = "non_residential", "Non-residential"


class StudentOrigin(models.TextChoices):
    INDIAN = "indian", "India"
    FOREIGN = "foreign", "Foreigner"


class FeeStructure(AuditedModel):
    """The academy's fee chart: what a seat costs at admission and every
    month, by programme (residential or not), package (days a week) and
    the student's country. Edited in Django admin. The admission desk
    and the monthly-fee form both read it (core.services.fees), so a new
    price is one admin edit, never a release.

    `days_per_week` is empty for "all days" (residential). `branch` is
    empty for a price that holds at every branch; a branch-specific row
    wins over it. A price change is a new row with a later
    `effective_from`, so what was charged before stays on record.
    """

    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="fee_structures",
        help_text="Leave empty for a price that holds at every branch.",
    )
    seat_type = models.CharField("programme", max_length=16, choices=SeatType.choices)
    days_per_week = models.PositiveSmallIntegerField(
        "package (days a week)",
        null=True,
        blank=True,
        help_text="Leave empty for all days (residential).",
    )
    student_origin = models.CharField(
        "country", max_length=10, choices=StudentOrigin.choices, default=StudentOrigin.INDIAN
    )
    admission_fee = models.DecimalField(
        max_digits=10, decimal_places=2, validators=[MinValueValidator(0)]
    )
    monthly_fee = models.DecimalField(
        max_digits=10, decimal_places=2, validators=[MinValueValidator(0)]
    )
    effective_from = models.DateField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["seat_type", "days_per_week", "student_origin", "-effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["branch", "seat_type", "days_per_week", "student_origin", "effective_from"],
                name="unique_fee_structure",
                nulls_distinct=False,
            )
        ]

    @property
    def package_label(self) -> str:
        return f"{self.days_per_week} days" if self.days_per_week else "All days"

    def __str__(self) -> str:
        return (
            f"{self.get_seat_type_display()} · {self.package_label} · "
            f"{self.get_student_origin_display()}"
        )

    def clean(self):
        if self.seat_type == SeatType.NON_RESIDENTIAL and not self.days_per_week:
            raise ValidationError({"days_per_week": "Required for a non-residential programme."})
        if self.seat_type == SeatType.RESIDENTIAL and self.days_per_week:
            raise ValidationError({"days_per_week": "Leave empty — residential is all days."})


class ConsentType(AuditedModel):
    """`version` lives here, not just as a free-floating string, so that
    `ConsentRecord.version` (copied at grant time) can be compared back
    against "what does this type currently say" — re-wording a consent's
    `body_text` next season bumps `version` and never retroactively changes
    what an already-granted record is taken to mean.
    """

    code = models.SlugField(max_length=50, unique=True)
    label = models.CharField(max_length=150)
    body_text = models.TextField()
    version = models.CharField(max_length=20)
    is_mandatory = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.label

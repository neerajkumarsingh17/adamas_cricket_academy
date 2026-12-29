"""Reading the academy's fee chart (core.models.FeeStructure).

One lookup, used by the admission desk (admission fee) and the Payments
page (monthly fee), so both always quote the same price.
"""

import datetime

from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import Branch, FeeStructure, SeatType, StudentOrigin


def fee_structure_for(
    *,
    residential: bool,
    days_per_week: int | None,
    student_origin: str | None = None,
    branch: Branch | None = None,
    on: datetime.date | None = None,
) -> FeeStructure | None:
    """The price row that applies, or None if the chart has none.

    Residential seats are "all days", so `days_per_week` is ignored for
    them. Among matching rows a branch-specific one beats an all-branch
    one, then the latest `effective_from` (not after `on`) wins.
    """
    on = on or timezone.localdate()
    seat_type = SeatType.RESIDENTIAL if residential else SeatType.NON_RESIDENTIAL
    if not residential and not days_per_week:
        return None

    rows = FeeStructure.objects.filter(
        is_active=True,
        seat_type=seat_type,
        student_origin=student_origin or StudentOrigin.INDIAN,
        days_per_week=None if residential else days_per_week,
        effective_from__lte=on,
    )
    branch_filter = Q(branch__isnull=True)
    if branch is not None:
        branch_filter |= Q(branch=branch)

    # Only this branch's rows and all-branch rows survive the filter, so
    # "branch_id, nulls last" puts the branch-specific price first.
    return (
        rows.filter(branch_filter)
        .order_by(F("branch_id").asc(nulls_last=True), "-effective_from")
        .first()
    )

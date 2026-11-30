"""Move existing students from the old ACA/2627/0001 code to the branch
format — {branch}{0001}{R|NR}, counted per branch and type.

    python manage.py renumber_student_codes          # preview only
    python manage.py renumber_student_codes --apply  # make the change

Oldest student first, from the same counters new approvals use, so the
numbers carry straight on afterwards. Only old-format codes (with a "/")
are touched: running it again, or after new students were approved, is
safe. Each student's branch comes from their admission
(student.services.branch_for_admission); R/NR from their current
residential status.

Already-printed ID cards keep the old code; re-issue them afterwards.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.admissions.student.models import Student
from apps.admissions.student.services import branch_for_admission
from apps.core.models import StudentCodeSequence
from apps.core.services.numbering import format_student_code, next_student_code


class Command(BaseCommand):
    help = "Re-number students with old-format codes into {branch}{0001}{R|NR}."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true", help="Make the change (default: preview only)."
        )

    def handle(self, *args, apply: bool = False, **options):
        students = list(
            Student.objects.filter(student_code__contains="/")
            .select_related("admission__intake__branch", "person")
            .order_by("created_at", "id")
        )
        if not students:
            self.stdout.write("No old-format student codes — nothing to do.")
            return

        if not apply:
            self._preview(students)
            return

        with transaction.atomic():
            for student in students:
                old = student.student_code
                student.student_code = next_student_code(
                    branch_for_admission(student.admission), residential=student.residential
                )
                # .save() per row (not .update()) so AuditedModel records it.
                student.save(update_fields=["student_code", "updated_at"])
                self.stdout.write(f"{old:>20}  ->  {student.student_code}   {student.person}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Re-numbered {len(students)} students. Re-issue their ID cards — "
                "printed cards still show the old code."
            )
        )

    def _preview(self, students):
        # Same numbers --apply would issue, worked out without touching the
        # counters.
        counters = {
            (seq.branch_id, seq.residential): seq.last_number
            for seq in StudentCodeSequence.objects.all()
        }
        for student in students:
            branch = branch_for_admission(student.admission)
            key = (branch.id, student.residential)
            counters[key] = counters.get(key, 0) + 1
            new = format_student_code(branch.code, counters[key], residential=student.residential)
            self.stdout.write(f"{student.student_code:>20}  ->  {new}   {student.person}")
        self.stdout.write(
            self.style.WARNING(
                f"Preview only — {len(students)} students. Run with --apply to make the change."
            )
        )

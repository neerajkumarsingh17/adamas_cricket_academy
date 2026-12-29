"""Student codes: one counter per branch, shared by residential and
non-residential students (ACA0014NR, then ACA0015R), instead of one per
branch and type.

Where both counters of a branch already exist, they are merged into one
that carries on from the higher number, so no code already issued can be
issued again.
"""

from django.db import migrations, models


def merge_counters(apps, schema_editor):
    StudentCodeSequence = apps.get_model("core", "StudentCodeSequence")
    by_branch: dict = {}
    for sequence in StudentCodeSequence.objects.order_by("-last_number", "id"):
        kept = by_branch.get(sequence.branch_id)
        if kept is None:
            by_branch[sequence.branch_id] = sequence  # highest number per branch
        else:
            sequence.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0011_branch_code_and_student_code_sequence"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="studentcodesequence", name="unique_student_code_sequence"
        ),
        migrations.RunPython(merge_counters, migrations.RunPython.noop),
        migrations.RemoveField(model_name="studentcodesequence", name="residential"),
        migrations.AddConstraint(
            model_name="studentcodesequence",
            constraint=models.UniqueConstraint(
                fields=("branch",), name="unique_student_code_sequence"
            ),
        ),
    ]

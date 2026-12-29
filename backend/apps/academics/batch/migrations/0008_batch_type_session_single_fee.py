"""Batch type (Residential / Non-Residential), session (Morning / Evening),
one monthly fee, and uniqueness on branch + type + session + name.

Existing rows:
  - batch_type: Residential when every active enrolment is a residential
    student (and there is at least one); otherwise Non-Residential.
  - monthly_fee: a batch that becomes Residential takes its old
    residential_monthly_fee as its one fee; others keep monthly_fee.
  - session: Morning if start_time is before 12:00, else Evening.
Then residential_monthly_fee is dropped and the unique constraint added
(fails loudly if two existing batches already collide — rename one first).
"""

import datetime

import django.db.models.functions.text
from django.db import migrations, models


def populate(apps, schema_editor):
    Batch = apps.get_model("batch", "Batch")
    BatchEnrollment = apps.get_model("batch", "BatchEnrollment")
    for batch in Batch.objects.all():
        flags = list(
            BatchEnrollment.objects.filter(batch=batch, is_active=True).values_list(
                "student__residential", flat=True
            )
        )
        residential = bool(flags) and all(flags)
        batch.batch_type = "residential" if residential else "non_residential"
        if residential and batch.residential_monthly_fee:
            batch.monthly_fee = batch.residential_monthly_fee
        batch.session = "morning" if batch.start_time < datetime.time(12, 0) else "evening"
        batch.save(update_fields=["batch_type", "monthly_fee", "session"])


class Migration(migrations.Migration):
    dependencies = [
        ("batch", "0007_batch_branch"),
        ("student", "0002_student_admission_student_admission_date_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="batch",
            name="batch_type",
            field=models.CharField(
                choices=[("residential", "Residential"), ("non_residential", "Non-Residential")],
                default="non_residential",
                max_length=20,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="batch",
            name="session",
            field=models.CharField(
                choices=[("morning", "Morning"), ("evening", "Evening")],
                default="morning",
                max_length=10,
            ),
            preserve_default=False,
        ),
        migrations.RunPython(populate, migrations.RunPython.noop),
        migrations.RemoveField(model_name="batch", name="residential_monthly_fee"),
        migrations.AddConstraint(
            model_name="batch",
            constraint=models.UniqueConstraint(
                models.F("branch"),
                models.F("batch_type"),
                models.F("session"),
                django.db.models.functions.text.Lower("name"),
                name="unique_batch_branch_type_session_name",
            ),
        ),
    ]

import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0009_building"),
    ]

    operations = [
        migrations.CreateModel(
            name="Branch",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("code", models.SlugField(unique=True)),
                ("name", models.CharField(max_length=120)),
                ("location_name", models.CharField(blank=True, max_length=120)),
                ("address", models.TextField(blank=True)),
                ("contact_number", models.CharField(blank=True, max_length=16)),
                ("description", models.TextField(blank=True)),
                (
                    "active_from",
                    models.DateField(help_text="First date admissions can be made at this branch."),
                ),
                ("is_active", models.BooleanField(default=True)),
                (
                    "is_default",
                    models.BooleanField(
                        default=False,
                        help_text="Pre-selected for new admissions. Only one branch can be default.",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "branches",
                "ordering": ["name"],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("is_default", True)),
                        fields=("is_default",),
                        name="single_default_branch",
                    )
                ],
            },
        ),
    ]

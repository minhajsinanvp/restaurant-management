import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("floor", "0005_landmark_position_pct"),
    ]

    operations = [
        migrations.CreateModel(
            name="TableGroup",
            fields=[
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="tenants.tenant")),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=64)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("SHARED", "Shared seating"),
                            ("FAMILY", "Family group"),
                            ("COMBINED", "Combined tables"),
                        ],
                        default="FAMILY",
                        max_length=16,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "ordering": ["name"],
            },
        ),
        migrations.AddField(
            model_name="diningtable",
            name="is_shareable",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="diningtable",
            name="group",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="tables",
                to="floor.tablegroup",
            ),
        ),
        migrations.AddField(
            model_name="tablegroup",
            name="primary_table",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="primary_for_groups",
                to="floor.diningtable",
            ),
        ),
        migrations.AddConstraint(
            model_name="tablegroup",
            constraint=models.UniqueConstraint(fields=("tenant", "name"), name="uniq_table_group_per_tenant"),
        ),
    ]

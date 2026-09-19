# Generated manually for PrintAgent heartbeat

import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0002_tenant_print_bill_on_close_tenant_print_kot_on_send_and_more"),
        ("printjobs", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="PrintAgent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("agent_id", models.SlugField(max_length=64)),
                (
                    "device_label",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                (
                    "transport",
                    models.CharField(blank=True, default="", max_length=32),
                ),
                (
                    "os_name",
                    models.CharField(blank=True, default="", max_length=32),
                ),
                (
                    "agent_version",
                    models.CharField(blank=True, default="", max_length=32),
                ),
                (
                    "printer_status",
                    models.CharField(blank=True, default="online", max_length=32),
                ),
                ("meta", models.JSONField(blank=True, default=dict)),
                ("last_seen", models.DateTimeField(blank=True, null=True)),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="%(class)ss",
                        to="core.tenant",
                    ),
                ),
            ],
            options={
                "ordering": ["-last_seen", "agent_id"],
            },
        ),
        migrations.AddIndex(
            model_name="printagent",
            index=models.Index(
                fields=["tenant", "last_seen"],
                name="printjobs_p_tenant__a9b2c1_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="printagent",
            constraint=models.UniqueConstraint(
                fields=("tenant", "agent_id"),
                name="printjobs_tenant_agent_id_uniq",
            ),
        ),
    ]

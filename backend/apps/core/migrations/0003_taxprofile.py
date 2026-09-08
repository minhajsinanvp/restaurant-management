# Generated manually — TaxProfile

import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0002_tenant_print_bill_on_close_tenant_print_kot_on_send_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="TaxProfile",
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
                ("code", models.SlugField(max_length=64)),
                ("name", models.CharField(max_length=128)),
                (
                    "rate_percent",
                    models.DecimalField(decimal_places=2, default=0, max_digits=5),
                ),
                (
                    "split_halves",
                    models.BooleanField(
                        default=True,
                        help_text="Receipt shows CGST/SGST as half of combined tax",
                    ),
                ),
                ("is_default", models.BooleanField(default=False)),
                ("is_active", models.BooleanField(default=True)),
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
                "ordering": ["rate_percent", "code"],
            },
        ),
        migrations.AddConstraint(
            model_name="taxprofile",
            constraint=models.UniqueConstraint(
                fields=("tenant", "code"), name="core_taxprofile_tenant_code_uniq"
            ),
        ),
    ]

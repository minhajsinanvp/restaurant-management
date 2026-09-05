# Generated manually for print routing settings

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0008_p0_ops"),
        ("printing", "0004_printer_purpose_job_kind"),
    ]

    operations = [
        migrations.AddField(
            model_name="restaurantsettings",
            name="kot_printer",
            field=models.ForeignKey(
                blank=True,
                help_text="Default printer for staff order KOTs (when no station printer).",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="printing.printer",
            ),
        ),
        migrations.AddField(
            model_name="restaurantsettings",
            name="bill_printer",
            field=models.ForeignKey(
                blank=True,
                help_text="Printer for cashier / customer bills.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="printing.printer",
            ),
        ),
        migrations.AddField(
            model_name="restaurantsettings",
            name="print_fallback_enabled",
            field=models.BooleanField(
                default=True,
                help_text="If primary printer offline/inactive, try another active printer.",
            ),
        ),
        migrations.AddField(
            model_name="restaurantsettings",
            name="print_fallback_to_cashier",
            field=models.BooleanField(
                default=True,
                help_text="Allow KOT to fall back to bill/cashier printer when kitchen printer fails.",
            ),
        ),
        migrations.AddField(
            model_name="restaurantsettings",
            name="staff_can_print_bill",
            field=models.BooleanField(
                default=False,
                help_text="Allow floor staff to print customer bill to the bill printer.",
            ),
        ),
    ]

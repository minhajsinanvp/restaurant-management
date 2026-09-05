from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("printing", "0004_printer_purpose_job_kind"),
        ("billing", "0009_print_routing"),
    ]

    operations = [
        migrations.AddField(
            model_name="restaurantsettings",
            name="staff_bill_printer",
            field=models.ForeignKey(
                blank=True,
                help_text="Printer for floor staff bill prints. Falls back to bill_printer when empty.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="printing.printer",
            ),
        ),
    ]

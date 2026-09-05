from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("printing", "0004_printer_purpose_job_kind"),
    ]

    operations = [
        migrations.AlterField(
            model_name="printjob",
            name="client_key",
            field=models.CharField(
                blank=True,
                db_index=True,
                default="",
                help_text="Idempotency key to avoid duplicate KOTs on offline retry.",
                max_length=191,
            ),
        ),
    ]

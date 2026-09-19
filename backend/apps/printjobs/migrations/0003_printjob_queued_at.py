import django.utils.timezone
from django.db import migrations, models


def backfill_queued_at(apps, schema_editor):
    PrintJob = apps.get_model("printjobs", "PrintJob")
    for job in PrintJob.objects.all().only("id", "created_at", "queued_at").iterator():
        PrintJob.objects.filter(pk=job.pk).update(queued_at=job.created_at)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0011_tenant_print_job_timeout_seconds"),
        ("printjobs", "0002_print_agent_heartbeat"),
    ]

    operations = [
        migrations.AddField(
            model_name="printjob",
            name="queued_at",
            field=models.DateTimeField(
                db_index=True, default=django.utils.timezone.now
            ),
        ),
        migrations.RunPython(backfill_queued_at, migrations.RunPython.noop),
        migrations.AlterModelOptions(
            name="printjob",
            options={"ordering": ["queued_at"]},
        ),
        migrations.AddIndex(
            model_name="printjob",
            index=models.Index(
                fields=["tenant", "status", "queued_at"],
                name="printjobs_p_tenant__q_at_idx",
            ),
        ),
    ]

# Supplier (pass) printer: print-jobs.md § Supplier printer (2026-11-02)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('printjobs', '0009_printagent_paper_mm'),
    ]

    operations = [
        migrations.AddField(
            model_name='printstation',
            name='is_supplier',
            field=models.BooleanField(default=False),
        ),
    ]

# Supplier printer → Tables: print-jobs.md § Supplier printer (2026-11-02 slice 2)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('printjobs', '0010_printstation_is_supplier'),
        ('tables', '0002_branch_support'),
    ]

    operations = [
        migrations.AddField(
            model_name='printstation',
            name='supplier_all_tables',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='printstation',
            name='supplier_takeaway',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='printstation',
            name='supplier_tables',
            field=models.ManyToManyField(blank=True, related_name='supplier_stations', to='tables.table'),
        ),
    ]

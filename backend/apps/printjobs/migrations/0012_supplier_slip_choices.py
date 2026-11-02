# Supplier printer → Shop choices: print-jobs.md § Supplier printer (2026-11-02 slice 3)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('printjobs', '0011_supplier_tables'),
    ]

    operations = [
        migrations.AddField(
            model_name='branchprintsettings',
            name='supplier_addon',
            field=models.CharField(choices=[('new_items', 'New items only'), ('full_order', 'Full order again')], default='new_items', max_length=16),
        ),
        migrations.AddField(
            model_name='branchprintsettings',
            name='supplier_cancel',
            field=models.CharField(choices=[('small', 'Small cancel slip'), ('full_order', 'Full order, item crossed')], default='small', max_length=16),
        ),
    ]

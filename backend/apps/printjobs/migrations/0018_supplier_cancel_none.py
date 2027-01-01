from django.db import migrations, models


class Migration(migrations.Migration):
    """New choice "none" only; no database change."""

    dependencies = [
        ("printjobs", "0017_print_job_kind_sales_statement"),
    ]

    operations = [
        migrations.AlterField(
            model_name="branchprintsettings",
            name="supplier_cancel",
            field=models.CharField(
                choices=[
                    ("small", "Small cancel slip"),
                    ("full_order", "Full order, item crossed"),
                    ("none", "No slip"),
                ],
                default="small",
                max_length=16,
            ),
        ),
    ]

from django.db import migrations, models


def mark_open_counter_bills(apps, schema_editor):
    """Open bills the counter's Print bill made before this field: the quick sale gives its
    order and its bill the same ``client_uuid``. Closed / void bills are left alone."""
    Invoice = apps.get_model("billing", "Invoice")
    Order = apps.get_model("orders", "Order")
    uuids = Order.objects.filter(
        is_quick_bill=True, client_uuid__isnull=False, invoice__status="open"
    ).values("client_uuid")
    Invoice.objects.filter(status="open", client_uuid__in=uuids).update(pay_later=True)


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0012_invoice_pre_bill_marker"),
        ("orders", "0014_order_is_quick_bill"),
    ]

    operations = [
        migrations.AddField(
            model_name="invoice",
            name="pay_later",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.RunPython(mark_open_counter_bills, migrations.RunPython.noop),
    ]

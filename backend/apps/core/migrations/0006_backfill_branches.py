# Backfill default branch for existing tenants + ops rows

from django.db import migrations


def backfill_branches(apps, schema_editor):
    Tenant = apps.get_model("core", "Tenant")
    Branch = apps.get_model("core", "Branch")
    Table = apps.get_model("tables", "Table")
    Reservation = apps.get_model("tables", "Reservation")
    Order = apps.get_model("orders", "Order")
    Invoice = apps.get_model("billing", "Invoice")
    StockItem = apps.get_model("inventory", "StockItem")
    StaffShift = apps.get_model("core", "StaffShift")

    for tenant in Tenant.objects.all():
        branch = Branch.objects.filter(
            tenant=tenant, is_default=True, is_active=True
        ).first()
        if branch is None:
            branch = Branch.objects.filter(tenant=tenant).order_by("created_at").first()
        if branch is None:
            branch = Branch.objects.create(
                tenant=tenant,
                code="main",
                name=tenant.name or "Main",
                is_default=True,
                is_active=True,
            )
        else:
            if not branch.is_default:
                Branch.objects.filter(tenant=tenant, is_default=True).update(
                    is_default=False
                )
                branch.is_default = True
                branch.is_active = True
                branch.save(update_fields=["is_default", "is_active"])

        Table.objects.filter(tenant=tenant, branch__isnull=True).update(branch=branch)
        Reservation.objects.filter(tenant=tenant, branch__isnull=True).update(
            branch=branch
        )
        Order.objects.filter(tenant=tenant, branch__isnull=True).update(branch=branch)
        Invoice.objects.filter(tenant=tenant, branch__isnull=True).update(branch=branch)
        StockItem.objects.filter(tenant=tenant, branch__isnull=True).update(
            branch=branch
        )
        StaffShift.objects.filter(tenant=tenant, branch__isnull=True).update(
            branch=branch
        )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0005_branch_support"),
        ("tables", "0002_branch_support"),
        ("orders", "0006_branch_support"),
        ("billing", "0004_branch_support"),
        ("inventory", "0003_branch_support"),
    ]

    operations = [
        migrations.RunPython(backfill_branches, noop),
    ]

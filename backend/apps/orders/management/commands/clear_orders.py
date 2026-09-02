"""Delete orders (and cascade items/payments/print jobs), reset tables to FREE."""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.billing.models import Payment
from apps.floor.models import DiningTable, TableStatus
from apps.orders.models import Order, OrderItem
from apps.printing.models import PrintJob
from apps.tenants.models import Tenant


class Command(BaseCommand):
    help = (
        "Clear Order / OrderItem / Payment / PrintJob rows so you can retest the floor. "
        "Resets matching DiningTable status to FREE. Menu, staff, and floor layout stay."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--tenant",
            type=str,
            default="bigdaycafe",
            help="Tenant slug to clear (default: bigdaycafe). Ignored with --all.",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Clear orders for every tenant.",
        )
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Skip confirmation prompt.",
        )

    def handle(self, *args, **options):
        if options["all"]:
            tenants = list(Tenant.objects.all().order_by("slug"))
            if not tenants:
                raise CommandError("No tenants found.")
            label = f"ALL tenants ({', '.join(t.slug for t in tenants)})"
        else:
            slug = options["tenant"]
            try:
                tenant = Tenant.objects.get(slug=slug)
            except Tenant.DoesNotExist as exc:
                raise CommandError(f"Tenant slug '{slug}' not found.") from exc
            tenants = [tenant]
            label = f"tenant '{tenant.slug}'"

        order_qs = Order.objects.filter(tenant__in=tenants)
        order_count = order_qs.count()
        item_count = OrderItem.objects.filter(order__tenant__in=tenants).count()
        payment_count = Payment.objects.filter(order__tenant__in=tenants).count()
        print_count = PrintJob.objects.filter(order__tenant__in=tenants).count()
        table_busy = DiningTable.objects.filter(
            tenant__in=tenants,
        ).exclude(status=TableStatus.FREE).count()

        self.stdout.write(
            f"Will clear {label}:\n"
            f"  Orders:      {order_count}\n"
            f"  Order items: {item_count}\n"
            f"  Payments:    {payment_count}\n"
            f"  Print jobs:  {print_count}\n"
            f"  Busy tables: {table_busy} → FREE"
        )

        if order_count == 0 and table_busy == 0:
            self.stdout.write(self.style.SUCCESS("Nothing to clear."))
            return

        if not options["yes"]:
            confirm = input("Type 'yes' to delete: ").strip().lower()
            if confirm != "yes":
                self.stdout.write(self.style.WARNING("Aborted."))
                return

        with transaction.atomic():
            deleted_orders, _ = order_qs.delete()
            freed = DiningTable.objects.filter(tenant__in=tenants).update(
                status=TableStatus.FREE,
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Soft-cleared orders (is_active=False on {deleted_orders} related rows). "
                f"Set {freed} table(s) to FREE. Restore from Django admin if needed."
            )
        )

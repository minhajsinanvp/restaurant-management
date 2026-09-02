"""Seed demo tenant data for development."""

from django.core.management.base import BaseCommand
from django.contrib.auth.hashers import make_password

from apps.accounts.models import Role, User
from apps.billing.models import RestaurantSettings
from apps.catalog.models import Category, MenuItem
from apps.floor.models import DiningTable, TableStatus
from apps.printing.models import Printer
from apps.tenants.models import Tenant


class Command(BaseCommand):
    help = "Seed demo tenant with Big Day Cafe reference data"

    def handle(self, *args, **options):
        superadmin, created = User.objects.update_or_create(
            username="superadmin",
            role=Role.SUPERADMIN,
            tenant=None,
            defaults={
                "name": "Danvelo Superadmin",
                "email": "superadmin@danvelo.in",
                "is_active": True,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if created or not superadmin.check_password("superadmin123"):
            superadmin.set_password("superadmin123")
            superadmin.save()

        tenant, _ = Tenant.objects.get_or_create(
            slug="bigdaycafe",
            defaults={"name": "Big Day Cafe", "is_active": True},
        )
        RestaurantSettings.objects.update_or_create(
            tenant=tenant,
            defaults={
                "restaurant_name": "Big Day Cafe",
                "phone": "+91 98765 43210",
                "address_line": "Karyavattom, Malappuram, Kerala",
                "gstin": "32AABCU9603R1ZM",
                "tax_percent": 5,
                "currency": "INR",
            },
        )

        admin, created = User.objects.update_or_create(
            tenant=tenant,
            username="admin",
            defaults={
                "name": "Owner Admin",
                "email": "admin@bigdaycafe.in",
                "role": Role.ADMIN,
                "is_active": True,
                "is_staff": True,
            },
        )
        if created or not admin.check_password("admin123"):
            admin.set_password("admin123")
            admin.save()

        for username, name, duty in [
            ("arjun", "Arjun Kumar", "FLOOR"),
            ("meera", "Meera Nair", "SERVER"),
            ("ravi", "Ravi Kitchen", "KITCHEN"),
        ]:
            user, _ = User.objects.update_or_create(
                tenant=tenant,
                username=username,
                defaults={"name": name, "role": Role.STAFF, "is_active": True, "duty": duty},
            )
            user.pin_hash = make_password("1234")
            user.duty = duty
            user.save(update_fields=["pin_hash", "duty"])

        categories_data = [
            ("Biryani", 1, [
                ("Thalassery Chicken Biryani", 220, True),
                ("Beef Biryani", 240, False),
                ("Veg Biryani", 180, True),
            ]),
            ("Snacks", 2, [
                ("Chicken Cutlet", 45, False),
                ("Veg Cutlet", 35, True),
                ("Parippu Vada", 15, True),
            ]),
            ("Beverages", 3, [
                ("Fresh Lime", 40, True),
                ("Chai", 20, True),
                ("Cold Coffee", 80, True),
            ]),
        ]

        for cat_name, sort_order, items in categories_data:
            cat, _ = Category.objects.update_or_create(
                tenant=tenant, name=cat_name, defaults={"sort_order": sort_order, "is_active": True}
            )
            for item_name, price, is_veg in items:
                MenuItem.objects.update_or_create(
                    tenant=tenant,
                    category=cat,
                    name=item_name,
                    defaults={"price": price, "is_veg": is_veg, "available": True},
                )

        favourites = ("Thalassery Chicken Biryani", "Beef Biryani", "Chai")
        MenuItem.objects.filter(tenant=tenant, name__in=favourites).update(is_favourite=True)

        for i in range(1, 9):
            DiningTable.objects.update_or_create(
                tenant=tenant,
                name=f"T{i}",
                defaults={"seats": 4, "zone": "Main Hall", "status": TableStatus.FREE, "sort_order": i},
            )

        Printer.objects.update_or_create(
            tenant=tenant,
            name="Kitchen Printer",
            defaults={"host": "192.168.1.50", "port": 9100, "is_active": True},
        )
        Printer.objects.update_or_create(
            tenant=tenant,
            name="Cashier Printer",
            defaults={"host": "192.168.1.51", "port": 9100, "is_active": True},
        )

        self.stdout.write(self.style.SUCCESS(f"Seeded tenant '{tenant.name}' (slug: {tenant.slug})"))
        self.stdout.write("  Superadmin: superadmin / superadmin123")
        self.stdout.write("  Admin: admin / admin123")
        self.stdout.write("  Floor: arjun / 1234 · Server: meera / 1234 · Kitchen: ravi / 1234")

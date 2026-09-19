"""Create Danvelo platform tenant + superuser for /ops login."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.core.models import User
from apps.core.services import PLATFORM_SLUG, ensure_platform_tenant


class Command(BaseCommand):
    help = "Create danvelo platform tenant + ops superuser (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--email", default="ops@danvelo.test")
        parser.add_argument("--password", default="ops-pass-12345")

    def handle(self, *args, **options):
        email = options["email"].strip().lower()
        password = options["password"]
        tenant = ensure_platform_tenant()
        user = User.objects.filter(tenant=tenant, email=email).first()
        if user is None:
            user = User.objects.create_superuser(
                email=email,
                password=password,
                tenant=tenant,
            )
            self.stdout.write(self.style.SUCCESS(f"Created ops user {email}"))
        else:
            user.is_superuser = True
            user.is_staff = True
            user.set_password(password)
            user.save()
            self.stdout.write(f"Updated ops user {email}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Ops login (no shop code):\n"
                f"  email={email}\n"
                f"  password={password}\n"
                f"  tenant={PLATFORM_SLUG}"
            )
        )

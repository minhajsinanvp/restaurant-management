"""Create MeelMate platform tenant + superuser for /superadmin login."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.core.models import User
from apps.core.services import ensure_platform_tenant


class Command(BaseCommand):
    help = "Create MeelMate platform tenant + ops superuser (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="meelmate")
        parser.add_argument("--email", default="")
        parser.add_argument("--password", required=True)

    def handle(self, *args, **options):
        username = (options["username"] or "meelmate").strip()
        email = (options["email"] or "").strip().lower() or f"{username}@meelmate.in"
        password = options["password"]
        tenant = ensure_platform_tenant()
        user = (
            User.objects.filter(tenant=tenant, login_name=username).first()
            or User.objects.filter(tenant=tenant, username=username).first()
            or User.objects.filter(tenant=tenant, email=email).first()
        )
        if user is None:
            user = User.objects.create_superuser(
                email=email,
                password=password,
                tenant=tenant,
                login_name=username,
            )
            self.stdout.write(self.style.SUCCESS(f"Created ops user {username}"))
        else:
            user.login_name = username
            user.username = f"{tenant.slug}__{username}"
            user.email = email
            user.is_superuser = True
            user.is_staff = True
            user.set_password(password)
            user.save()
            self.stdout.write(f"Updated ops user {username}")
        # The staff tenant can be "danvelo" as well as "platform" (PLATFORM_SLUGS), and Django
        # admin signs in with the full username, so print the real ones.
        self.stdout.write(
            self.style.SUCCESS(
                f"Superadmin login (no shop code):\n"
                f"  username={username}\n"
                f"  email={email}\n"
                f"  tenant={tenant.slug}\n"
                f"Django admin login (/admin/):\n"
                f"  username={user.username}"
            )
        )

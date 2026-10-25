"""Create the three field-test shops on the LOCAL dev database (never staging or prod).

Run from the repo root:
    docker exec -i meelmate-api-1 python manage.py shell < .claude/skills/restaurant-field-test/setup_shops.py

Safe to re-run: a shop that already exists is kept as it is (yesterday's bills stay, so
the next run is "day 2"), and only its trial is extended. For a brand-new shop, pass a
suffix: docker exec -i -e FT_SUFFIX=2 meelmate-api-1 python manage.py shell < ...

Logins are local test values (same password as the Kerala demo pack's staff).
"""
import os
from datetime import timedelta

from django.utils import timezone

from apps.core.branch_services import ensure_default_branch
from apps.core.gst import gstin_check_char
from apps.core.models import Tenant
from apps.core.plan_modules import features_for_preset
from apps.core.services import (
    DEFAULT_TRIAL_DAYS,
    list_tenant_feature_keys,
    provision_trial_tenant,
    set_tenant_features,
    set_tenant_trial_days,
)
from apps.core.shop_profile import update_shop_profile

PASSWORD = "pass12345"
SUFFIX = os.environ.get("FT_SUFFIX", "").strip()



def test_gstin(first14: str) -> str:
    """Fixture-style GSTIN (AAAAA0000A pattern from the backend tests) with a valid check digit."""
    return first14 + gstin_check_char(first14)


# Tax IDs below are test-fixture values (backend tests), not real shops.
SHOPS = [
    {
        "size": "small",
        "slug": "ft-chayakada",
        "name": "Rahim's Chaya & Cool Bar",
        "preset": "counter",
        "seed_demo": False,  # owner adds their own menu on day 0 (onboarding test)
        "profile": {
            "legal_name": "Rahim's Chaya & Cool Bar",
            "tax_regime": Tenant.TaxRegime.UNREGISTERED,
            "state_code": "32",
            "address_line1": "Bus stand road",
            "city": "Kondotty",
            "pincode": "673638",
        },
    },
    {
        "size": "medium",
        "slug": "ft-malabar",
        "name": "Malabar Family Restaurant",
        "preset": "small",
        # A GST restaurant also needs bills, day close, shifts and its legal/tax pages.
        "extra": {
            "billing.bills",
            "billing.day_close",
            "staff.shifts",
            "reports.audit",
            "settings.shop_profile",
            "settings.tax",
        },
        "seed_demo": True,  # Kerala menu, tables, demo cashier / waiter / kitchen
        "profile": {
            "legal_name": "Malabar Family Restaurant",
            "tax_regime": Tenant.TaxRegime.REGULAR,
            "gstin": test_gstin("32AAAAA0000A1Z"),
            "fssai_license": "11322999000123",
            "state_code": "32",
            "address_line1": "Calicut road",
            "city": "Manjeri",
            "pincode": "676121",
        },
    },
    {
        "size": "big",
        "slug": "ft-biriyani",
        "name": "Kozhikode Biriyani House",
        "preset": "big",
        "seed_demo": True,  # + stock and recipes; the owner opens branch 2 in Admin
        "profile": {
            "legal_name": "Kozhikode Biriyani House Pvt Ltd",
            "tax_regime": Tenant.TaxRegime.REGULAR,
            "gstin": test_gstin("32BBBBB1111B1Z"),
            "fssai_license": "99999999999999",
            "state_code": "32",
            "address_line1": "Mavoor road",
            "city": "Kozhikode",
            "pincode": "673004",
        },
    },
]

for shop in SHOPS:
    slug = f"{shop['slug']}-{SUFFIX}" if SUFFIX else shop["slug"]
    tenant = Tenant.objects.filter(slug=slug).first()
    if tenant is None:
        tenant = provision_trial_tenant(
            slug=slug,
            name=shop["name"],
            password=PASSWORD,
            owner_username="owner",
            preset=shop["preset"],
            seed_demo=shop["seed_demo"],
        )
        state = "created"
    else:
        ensure_default_branch(tenant=tenant)
        if tenant.trial_ends_at is None or tenant.trial_ends_at <= timezone.now() + timedelta(days=3):
            set_tenant_trial_days(tenant, DEFAULT_TRIAL_DAYS)
        state = "kept (next day)"
    if shop.get("extra"):
        wanted = features_for_preset(shop["preset"]) | shop["extra"]
        if not wanted <= set(list_tenant_feature_keys(tenant)):
            set_tenant_features(tenant, wanted)
    if not tenant.legal_name:
        try:
            update_shop_profile(tenant=tenant, data=shop["profile"])
        except Exception as exc:  # report and keep going; the owner can fix it in Admin
            print(f"  ! {slug}: shop profile not saved ({exc})")
    staff = "owner" + ("" if not shop["seed_demo"] else ", cashier, waiter, kitchen")
    preset = shop["preset"] + ("+" if shop.get("extra") else "")
    print(f"{shop['size']:<6} {slug:<16} {state:<16} preset={preset:<8} logins: {staff} / {PASSWORD}")

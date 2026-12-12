from __future__ import annotations

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import Plan, PlanFeature, TaxProfile, Tenant, User
from apps.core.plan_modules import (
    ALL_MODULE_KEYS,
    CORE_KEYS,
    PRESETS,
    apply_toggle,
    infer_preset,
    resolve_features,
)
from apps.core.services import (
    ensure_platform_tenant,
    generate_owner_password,
    provision_trial_tenant,
)


class OpsAdminTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="meelmate@meelmate.in",
            password="ops-pass-12345",
            tenant=self.platform,
            login_name="meelmate",
        )

    def _ops_token(self) -> str:
        return Token.objects.create(user=self.ops).key

    def test_ops_login_no_slug(self):
        res = self.client.post(
            "/api/v1/ops/login/",
            {"username": "meelmate", "password": "ops-pass-12345"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["data"]["token"])

    def test_shop_owner_cannot_ops_login(self):
        provision_trial_tenant(
            slug="cafex",
            name="Cafe X",
            owner_email="owner@cafex.test",
            password="pass12345",
        )
        res = self.client.post(
            "/api/v1/ops/login/",
            {"email": "owner@cafex.test", "password": "pass12345"},
            format="json",
        )
        self.assertEqual(res.status_code, 401)

    def test_create_trial_shop_and_owner_login(self):
        token = Token.objects.create(user=self.ops)
        res = self.client.post(
            "/api/v1/ops/tenants/",
            {
                "name": "Harbor Cafe",
                "slug": "harbor",
                "owner_username": "owner",
                "owner_email": "owner@harbor.test",
                "seed_demo": True,
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 201)
        login = res.data["data"]["login"]
        self.assertEqual(login["shop_code"], "harbor")
        self.assertEqual(login["subdomain"], "harbor")
        self.assertEqual(login["domain"], "meelmate.in")
        self.assertEqual(login["url"], "https://harbor.meelmate.in")
        self.assertEqual(login["username"], "owner")
        self.assertEqual(login["email"], "owner@harbor.test")
        self.assertTrue(login["password"])
        tenant = res.data["data"]["tenant"]
        self.assertTrue(tenant.get("print_agent_token"))

        rotate = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/print-agent-token/",
            {"rotate": True},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(rotate.status_code, 200)
        self.assertNotEqual(
            rotate.data["data"]["print_agent_token"],
            tenant["print_agent_token"],
        )

        confirm = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/print-agent-token/",
            {"action": "confirm"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(confirm.status_code, 200)
        self.assertTrue(confirm.data["data"]["print_agent_confirmed"])

        locked = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/print-agent-token/",
            {"action": "rotate"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(locked.status_code, 400)

        unlock = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/print-agent-token/",
            {"action": "republish"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(unlock.status_code, 200)
        self.assertFalse(unlock.data["data"]["print_agent_confirmed"])

        shop = self.client.post(
            "/api/v1/auth/login/",
            {"username": "owner", "password": login["password"]},
            format="json",
            HTTP_X_TENANT_SLUG="harbor",
        )
        self.assertEqual(shop.status_code, 200)
        by_email = self.client.post(
            "/api/v1/auth/login/",
            {"email": "owner@harbor.test", "password": login["password"]},
            format="json",
            HTTP_X_TENANT_SLUG="harbor",
        )
        self.assertEqual(by_email.status_code, 200)
        seed = res.data["data"]["seed"]
        self.assertGreaterEqual(seed["menu_items"], 15)
        self.assertGreaterEqual(seed.get("menu_variants", 0), 10)
        self.assertGreaterEqual(seed.get("categories", 0), 6)
        # Basic preset (ops default): no Kitchen screen → no demo kitchen login (plan-modules.md).
        self.assertFalse(any(s["role"] == "kitchen" for s in seed["staff"]))
        self.assertTrue(any(s["role"] == "cashier" for s in seed["staff"]))

        clear = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/clear-demo/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(clear.status_code, 200)
        cleared = clear.data["data"]["cleared"]
        self.assertGreaterEqual(cleared["menu_items"], 15)
        self.assertGreaterEqual(cleared["categories"], 6)

        reseed = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/seed/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(reseed.status_code, 200)
        self.assertGreaterEqual(reseed.data["data"]["seed"]["menu_items"], 15)

        listed = self.client.get(
            "/api/v1/ops/tenants/",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(listed.status_code, 200)
        slugs = {row["slug"] for row in listed.data["data"]}
        self.assertIn("harbor", slugs)
        self.assertNotIn("platform", slugs)
        self.assertNotIn("danvelo", slugs)

    def test_reserved_slug_rejected(self):
        token = Token.objects.create(user=self.ops)
        res = self.client.post(
            "/api/v1/ops/tenants/",
            {
                "name": "API Shop",
                "slug": "api",
                "owner_username": "owner",
                "owner_email": "owner@api.test",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertIn("reserved", res.data["error"]["message"].lower())

    def test_create_small_and_big_presets(self):
        token = self._ops_token()
        small = self.client.post(
            "/api/v1/ops/tenants/",
            {
                "name": "Small Cafe",
                "slug": "smallcafe",
                "owner_username": "owner",
                "owner_email": "owner@small.test",
                "preset": "small",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(small.status_code, 201)
        # Old codes are still accepted on input: small → restaurant (plan-modules.md).
        self.assertEqual(small.data["data"]["tenant"]["preset"], "restaurant")
        self.assertEqual(small.data["data"]["tenant"]["describe"]["label"], "Restaurant")
        self.assertEqual(
            set(small.data["data"]["tenant"]["features"]),
            set(PRESETS["restaurant"]),
        )
        self.assertEqual(small.data["data"]["tenant"]["days_left"], 14)

        big = self.client.post(
            "/api/v1/ops/tenants/",
            {
                "name": "Big Cafe",
                "slug": "bigcafe",
                "owner_username": "owner",
                "owner_email": "owner@big.test",
                "preset": "big",
                "trial_days": 30,
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(big.status_code, 201)
        self.assertEqual(big.data["data"]["tenant"]["preset"], "everything")
        self.assertEqual(
            set(big.data["data"]["tenant"]["features"]),
            set(PRESETS["everything"]),
        )
        self.assertEqual(big.data["data"]["tenant"]["days_left"], 30)
        # Per-tenant plans — toggles do not share
        self.assertNotEqual(
            Tenant.objects.get(slug="smallcafe").plan_id,
            Tenant.objects.get(slug="bigcafe").plan_id,
        )

    def test_feature_cascade_and_isolation(self):
        token = self._ops_token()
        a = provision_trial_tenant(
            slug="shopa",
            name="Shop A",
            owner_email="a@test.com",
            password="pass12345",
            preset="big",
        )
        b = provision_trial_tenant(
            slug="shopb",
            name="Shop B",
            owner_email="b@test.com",
            password="pass12345",
            preset="big",
        )
        res = self.client.patch(
            f"/api/v1/ops/tenants/{a.id}/features/",
            {"features": ["billing.pos"], "confirm_core_off": True},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 200)
        # POS billing needs the Menu, which cascades in.
        self.assertEqual(set(res.data["data"]["features"]), {"billing.pos", "catalog.menu"})
        self.assertFalse(a.has_feature("orders.kds"))
        self.assertFalse(a.has_feature("tables.floor"))
        # sibling still has big set
        self.assertTrue(b.has_feature("orders.kds"))
        self.assertTrue(b.has_feature("tables.floor"))

        enable_tables = self.client.patch(
            f"/api/v1/ops/tenants/{a.id}/features/",
            {"features": ["tables.floor"]},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(enable_tables.status_code, 200)
        # parents auto-enabled; tables no longer need the kitchen screen
        self.assertEqual(
            set(enable_tables.data["data"]["features"]),
            {"catalog.menu", "billing.pos", "tables.floor"},
        )

    def test_create_counter_preset(self):
        token = self._ops_token()
        res = self.client.post(
            "/api/v1/ops/tenants/",
            {
                "name": "Counter Cafe",
                "slug": "countercafe",
                "owner_username": "owner",
                "preset": "counter",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 201)
        tenant = res.data["data"]["tenant"]
        self.assertEqual(tenant["preset"], "counter")
        self.assertEqual(set(tenant["features"]), set(PRESETS["counter"]))
        self.assertNotIn("tables.floor", tenant["features"])
        self.assertIn("settings.shop_profile", tenant["features"])
        self.assertEqual(tenant["describe"]["label"], "Counter shop")

    def test_patch_trial_days(self):
        token = self._ops_token()
        tenant = provision_trial_tenant(
            slug="trialshop",
            name="Trial Shop",
            owner_email="t@test.com",
            password="pass12345",
            trial_days=14,
        )
        res = self.client.patch(
            f"/api/v1/ops/tenants/{tenant.id}/",
            {"trial_days": 45},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["days_left"], 45)
        tenant.refresh_from_db()
        self.assertGreaterEqual(
            (tenant.trial_ends_at - timezone.now()).days, 44
        )

    def test_patch_shop_details_and_slug(self):
        token = self._ops_token()
        tenant = provision_trial_tenant(
            slug="oldcafe",
            name="Old Cafe",
            owner_email="owner@oldcafe.test",
            owner_username="owner",
            password="pass12345",
        )
        owner = User.objects.get(tenant=tenant, role=User.Role.OWNER)
        self.assertEqual(owner.username, "oldcafe__owner")
        res = self.client.patch(
            f"/api/v1/ops/tenants/{tenant.id}/",
            {
                "name": "Harbor Cafe",
                "slug": "harbor",
                "owner_username": "harbor",
                "owner_email": "owner@harbor.test",
                "status": "active",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 200)
        data = res.data["data"]
        self.assertEqual(data["name"], "Harbor Cafe")
        self.assertEqual(data["slug"], "harbor")
        self.assertEqual(data["subdomain"], "harbor")
        self.assertEqual(data["owner_username"], "harbor")
        self.assertEqual(data["owner_email"], "owner@harbor.test")
        self.assertEqual(data["status"], "active")
        tenant.refresh_from_db()
        owner.refresh_from_db()
        self.assertEqual(tenant.slug, "harbor")
        self.assertEqual(owner.login_name, "harbor")
        self.assertEqual(owner.username, "harbor__harbor")
        self.assertEqual(tenant.plan.code, "shop_harbor")

    def test_create_shop_without_owner_email(self):
        token = self._ops_token()
        res = self.client.post(
            "/api/v1/ops/tenants/",
            {
                "name": "No Email Cafe",
                "slug": "noemail",
                "owner_username": "noemail",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 201)
        data = res.data["data"]
        self.assertEqual(data["login"]["username"], "noemail")
        self.assertEqual(data["login"]["email"], "")
        self.assertFalse(data["tenant"]["owner_email"])
        # Alternating case from shop code + 2–3 specials + 4 digits
        pwd = data["login"]["password"]
        letters_only = "".join(c for c in pwd if c.isalnum())
        self.assertTrue(letters_only.startswith("NoEmAiL"))
        self.assertGreaterEqual(sum(1 for c in pwd if c in "@#!$%*&"), 2)
        self.assertTrue(pwd[-4:].isdigit())

    def test_create_shop_starts_empty_without_seed_demo(self):
        """A real shop gets no Kerala menu, tables, stock or demo staff unless asked."""
        from apps.catalog.models import Category, MenuItem
        from apps.inventory.models import StockItem
        from apps.tables.models import Table

        token = self._ops_token()
        res = self.client.post(
            "/api/v1/ops/tenants/",
            {"name": "Fresh Cafe", "slug": "fresh", "owner_username": "fresh"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 201)
        self.assertIsNone(res.data["data"]["seed"])
        tenant = Tenant.objects.get(slug="fresh")
        self.assertFalse(MenuItem.objects.filter(tenant=tenant).exists())
        self.assertFalse(Category.objects.filter(tenant=tenant).exists())
        self.assertFalse(Table.objects.filter(tenant=tenant).exists())
        self.assertFalse(StockItem.objects.filter(tenant=tenant).exists())
        self.assertEqual(
            list(User.objects.filter(tenant=tenant).values_list("role", flat=True)),
            [User.Role.OWNER],
        )
        # Tax profiles still come with every shop (tax-profile.md § Seed).
        self.assertTrue(TaxProfile.objects.filter(tenant=tenant).exists())

        seeded = self.client.post(
            f"/api/v1/ops/tenants/{tenant.id}/seed/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(seeded.status_code, 200)
        self.assertGreaterEqual(seeded.data["data"]["seed"]["menu_items"], 15)
        # Basic preset: demo tables only with the Tables switch (plan-modules.md).
        self.assertFalse(Table.objects.filter(tenant=tenant).exists())

    def test_generate_owner_password_from_shop_code(self):
        pwd = generate_owner_password(seed="codesap-cafe")
        # Alternating base letters still present (symbols woven between).
        letters_only = "".join(c for c in pwd if c.isalnum())
        self.assertTrue(letters_only.startswith("CoDeSaPcAfE"))
        self.assertTrue(pwd[-4:].isdigit())
        symbols = [c for c in pwd if c in "@#!$%*&"]
        self.assertGreaterEqual(len(symbols), 2)
        self.assertLessEqual(len(symbols), 3)
        # Not the old guessable trailing @#### form.
        self.assertNotRegex(pwd, r"^CoDeSaPcAfE@\d{4}$")
        again = generate_owner_password(seed="codesap-cafe")
        again_letters = "".join(c for c in again if c.isalnum())
        self.assertTrue(again_letters.startswith("CoDeSaPcAfE"))

    def test_patch_clears_optional_owner_email(self):
        token = self._ops_token()
        tenant = provision_trial_tenant(
            slug="clearemail",
            name="Clear Email",
            owner_email="keep@test.com",
            owner_username="clearemail",
            password="pass12345",
        )
        res = self.client.patch(
            f"/api/v1/ops/tenants/{tenant.id}/",
            {"owner_email": ""},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data["data"]["owner_email"])

    def test_fork_shared_pro_trial_on_feature_edit(self):
        token = self._ops_token()
        shared, _ = Plan.objects.get_or_create(
            code="pro_trial", defaults={"name": "Pro Trial"}
        )
        PlanFeature.objects.update_or_create(
            plan=shared,
            feature_key="billing.pos",
            defaults={"enabled": True},
        )
        PlanFeature.objects.update_or_create(
            plan=shared,
            feature_key="orders.kds",
            defaults={"enabled": True},
        )
        tenant = Tenant.objects.create(
            slug="legacy",
            name="Legacy",
            status=Tenant.Status.TRIAL,
            plan=shared,
            trial_ends_at=timezone.now(),
        )
        res = self.client.patch(
            f"/api/v1/ops/tenants/{tenant.id}/features/",
            {"preset": "big"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 200)
        tenant.refresh_from_db()
        self.assertEqual(tenant.plan.code, "shop_legacy")
        self.assertEqual(set(res.data["data"]["features"]), set(PRESETS["everything"]))

    def test_shop_preview_as_owner_admin(self):
        token = self._ops_token()
        tenant = provision_trial_tenant(
            slug="peekcafe",
            name="Peek Cafe",
            owner_email="owner@peek.test",
            owner_username="owner",
            password="pass12345",
        )
        res = self.client.post(
            f"/api/v1/ops/tenants/{tenant.id}/preview/",
            {"surface": "admin"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(res.status_code, 200)
        data = res.data["data"]
        self.assertEqual(data["surface"], "admin")
        self.assertEqual(data["slug"], "peekcafe")
        self.assertEqual(data["path"], "/admin/login")
        self.assertEqual(data["as_role"], "owner")
        self.assertEqual(data["as_username"], "owner")
        self.assertTrue(data["token"])

        me = self.client.get(
            "/api/v1/auth/me/",
            HTTP_AUTHORIZATION=f"Token {data['token']}",
            HTTP_X_TENANT_SLUG="peekcafe",
        )
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["data"]["user"]["role"], "owner")
        self.assertIsNone(data["handoff_code"])  # no browser binding sent

        res = self.client.post(
            f"/api/v1/ops/tenants/{tenant.id}/preview/",
            {"surface": "admin", "handoff_binding": "ops-browser-nonce-0123456789"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        redeem = APIClient().post(
            "/api/v1/auth/handoff/redeem/",
            {
                "code": res.data["data"]["handoff_code"],
                "surface": "admin",
                "binding": "ops-browser-nonce-0123456789",
            },
            format="json",
            HTTP_X_TENANT_SLUG="peekcafe",
        )
        self.assertEqual(redeem.status_code, 200)
        self.assertEqual(redeem.data["data"]["user"]["role"], "owner")

    def test_shop_preview_requires_ops(self):
        tenant = provision_trial_tenant(
            slug="nope",
            name="Nope",
            owner_email="o@nope.test",
            password="pass12345",
        )
        owner = User.objects.get(tenant=tenant, role=User.Role.OWNER)
        owner_token = Token.objects.create(user=owner).key
        res = self.client.post(
            f"/api/v1/ops/tenants/{tenant.id}/preview/",
            {"surface": "pos"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {owner_token}",
        )
        self.assertEqual(res.status_code, 403)


class PlanModulesUnitTests(TestCase):
    def test_disable_pos_drops_dependents(self):
        selected = apply_toggle(PRESETS["everything"], "billing.pos", False)
        # Independent modules stay; dependents of billing are removed, recursively
        # (tables → reservations).
        self.assertEqual(
            selected,
            {
                "catalog.menu",
                "core.staff",
                "settings.shop_profile",
                "settings.tax",
                "inventory.stock",
                "inventory.purchasing",
                "inventory.waste",
                "inventory.transfers",
                "inventory.production",
                "tenant.branches",
                "hr.biometric",
                "hr.payroll",
                "staff.shifts",
                "reports.audit",
            },
        )

    def test_enable_child_pulls_parents(self):
        selected = resolve_features(["tables.floor"])
        self.assertEqual(selected, {"catalog.menu", "billing.pos", "tables.floor"})

    def test_kitchen_screen_off_keeps_tables_and_printers(self):
        selected = apply_toggle(PRESETS["everything"], "orders.kds", False)
        self.assertEqual(selected, set(PRESETS["everything"]) - {"orders.kds"})

    def test_everything_is_all_and_basic_is_core(self):
        self.assertEqual(set(PRESETS["everything"]), set(ALL_MODULE_KEYS))
        self.assertEqual(set(PRESETS["basic"]), set(CORE_KEYS))
        self.assertEqual(len(ALL_MODULE_KEYS), 23)

    def test_reservations_pull_in_tables_and_billing(self):
        self.assertEqual(
            resolve_features(["tables.reservations"]),
            {"catalog.menu", "billing.pos", "tables.floor", "tables.reservations"},
        )
        self.assertNotIn(
            "tables.reservations",
            apply_toggle(PRESETS["everything"], "tables.floor", False),
        )

    def test_page_modules_migration_keeps_every_existing_page(self):
        """Migration core 0024: existing plans get the page modules on, except pages whose
        parent module the plan doesn't have."""
        import importlib

        from django.apps import apps as django_apps

        migration = importlib.import_module(
            "apps.core.migrations.0024_page_modules_on_for_existing_plans"
        )
        page_keys = set(migration.PAGE_MODULES)
        full = Plan.objects.create(code="old_full", name="Old full")
        counter = Plan.objects.create(code="old_counter", name="Old counter")
        for key in ("billing.pos", "orders.kds", "tables.floor"):
            PlanFeature.objects.create(plan=full, feature_key=key, enabled=True)
        PlanFeature.objects.create(plan=counter, feature_key="billing.pos", enabled=True)
        PlanFeature.objects.create(plan=counter, feature_key="tables.floor", enabled=False)
        migration.forwards(django_apps, None)
        migration.forwards(django_apps, None)  # idempotent

        def on(plan):
            return set(
                PlanFeature.objects.filter(plan=plan, enabled=True).values_list(
                    "feature_key", flat=True
                )
            )

        self.assertTrue(page_keys <= on(full))
        self.assertEqual(
            on(counter),
            {"billing.pos"} | (page_keys - {"tables.reservations"}),
        )

    def test_presets_infer_back(self):
        for code, keys in PRESETS.items():
            self.assertEqual(infer_preset(keys), code)
        self.assertEqual(infer_preset({"billing.pos"}), "custom")

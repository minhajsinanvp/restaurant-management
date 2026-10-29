from __future__ import annotations

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import Branch, PlanFeature, User
from apps.core.services import provision_trial_tenant
from apps.tables.models import Table
from apps.tables.services import create_table


class BranchTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="brcafe",
            name="Branch Cafe",
            owner_email="owner@brcafe.test",
            password="pass12345",
        )
        self.client = APIClient()
        owner = User.objects.get(email="owner@brcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        self.auth = {
            "HTTP_X_TENANT_SLUG": "brcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }

    def test_default_branch_on_provision(self):
        b = Branch.objects.filter(tenant=self.tenant, is_default=True).first()
        self.assertIsNotNone(b)
        self.assertEqual(b.code, "main")

    def test_second_branch_and_table_scope(self):
        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan,
            feature_key="tenant.branches",
            defaults={"enabled": True},
        )
        # Kerala seed already owns T1..T8 on the main branch; use a fresh code.
        main = Branch.objects.get(tenant=self.tenant, is_default=True)
        create_table(tenant=self.tenant, code="Z1", branch=main)

        create = self.client.post(
            "/api/v1/branches/",
            {"code": "east", "name": "East Wing"},
            format="json",
            **self.auth,
        )
        self.assertEqual(create.status_code, 201)
        east_id = create.data["data"]["id"]

        floor_main = self.client.get(
            "/api/v1/tables/floor/",
            HTTP_X_BRANCH_ID=str(main.id),
            **self.auth,
        )
        self.assertEqual(floor_main.status_code, 200)
        codes_main = {r["table"]["code"] for r in floor_main.data["data"]}
        self.assertIn("Z1", codes_main)

        made = self.client.post(
            "/api/v1/tables/",
            {"code": "Z1", "name": "East Z1", "capacity": 4},
            format="json",
            HTTP_X_BRANCH_ID=east_id,
            **self.auth,
        )
        self.assertEqual(made.status_code, 201)
        self.assertEqual(Table.objects.filter(tenant=self.tenant, code="Z1").count(), 2)

        floor_east = self.client.get(
            "/api/v1/tables/floor/",
            HTTP_X_BRANCH_ID=east_id,
            **self.auth,
        )
        codes_east = {r["table"]["code"] for r in floor_east.data["data"]}
        self.assertEqual(codes_east, {"Z1"})
        self.assertEqual(floor_east.data["data"][0]["table"]["name"], "East Z1")

    def test_second_branch_blocked_without_feature(self):
        PlanFeature.objects.filter(
            plan=self.tenant.plan, feature_key="tenant.branches"
        ).update(enabled=False)
        res = self.client.post(
            "/api/v1/branches/",
            {"code": "west", "name": "West"},
            format="json",
            **self.auth,
        )
        # Module gate (plan-modules.md § Server gating map); the service keeps its own
        # "one active branch" check for internal callers.
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "feature_disabled")
        self.assertEqual(res.data["error"]["details"], {"module": "tenant.branches"})

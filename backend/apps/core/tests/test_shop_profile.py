"""Shop legal profile: GSTIN/FSSAI/state validation, settings API, branch overrides."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core import gst
from apps.core.branch_services import ensure_default_branch
from apps.core.plan_modules import features_for_preset
from apps.core.services import provision_trial_tenant
from apps.core.shop_profile import resolve_supplier

User = get_user_model()
KL_GSTIN = "32ABCDE1234F1Z9"
KA_GSTIN = "29AAACM1234K1ZJ"


class GstValidatorTests(SimpleTestCase):
    def test_gstin(self):
        self.assertEqual(gst.validate_gstin(" 32abcde1234f1z9 "), KL_GSTIN)
        self.assertEqual(gst.validate_gstin("27AAPFU0939F1ZV"), "27AAPFU0939F1ZV")  # GSTN sample
        self.assertEqual(gst.validate_gstin(""), "")
        for bad in ("32ABCDE1234F1Z", "32ABCDE1234F1X9", "32ABCDE1234F1Z8", "99ABCDE1234F1Z9"):
            with self.assertRaises(ValueError):
                gst.validate_gstin(bad)
        with self.assertRaises(ValueError):
            gst.validate_gstin(KL_GSTIN, state_code="29")

    def test_fssai_state_vpa(self):
        self.assertEqual(gst.validate_fssai("11223344556677"), "11223344556677")
        with self.assertRaises(ValueError):
            gst.validate_fssai("1122334455667")
        self.assertEqual(gst.validate_state_code("32"), "32")
        self.assertEqual(gst.state_name("32"), "Kerala")
        with self.assertRaises(ValueError):
            gst.validate_state_code("25")
        with self.assertRaises(ValueError):
            gst.validate_upi_vpa("not-a-vpa")


class ShopProfileApiTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="profcafe", name="Prof Cafe", owner_email="owner@profcafe.test", password="pass12345",
            # Branch legal overrides are edited on Admin › Branches (server-gated, plan-modules.md).
            features=features_for_preset("restaurant") | {"tenant.branches"},
        )
        self.owner = User.objects.get(email="owner@profcafe.test")
        self.client = APIClient()
        self.h = {
            "HTTP_X_TENANT_SLUG": "profcafe",
            "HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=self.owner).key}",
        }

    def test_get_and_patch_profile(self):
        res = self.client.get("/api/v1/tenant/settings/", **self.h)
        self.assertEqual(res.status_code, 200)
        data = res.data["data"]
        self.assertIn("gstin", data["missing"])
        self.assertEqual(
            [r["value"] for r in data["options"]["tax_regimes"]],
            ["regular", "specified_premises", "composition", "unregistered"],
        )
        self.assertIn({"code": "32", "name": "Kerala"}, data["options"]["states"])

        res = self.client.patch(
            "/api/v1/tenant/settings/",
            {
                "legal_name": "Prof Cafe LLP",
                "gstin": KL_GSTIN.lower(),
                "fssai_license": "11223344556677",
                "tax_regime": "composition",
                "address_line1": "Broadway",
            },
            format="json", **self.h,
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["gstin"], KL_GSTIN)
        self.assertEqual(res.data["data"]["state_code"], "32")  # derived from GSTIN
        self.assertEqual(res.data["data"]["missing"], [])

    def test_patch_validation_errors_per_field(self):
        res = self.client.patch(
            "/api/v1/tenant/settings/",
            {"gstin": KL_GSTIN, "state_code": "29", "fssai_license": "123"},
            format="json", **self.h,
        )
        self.assertEqual(res.status_code, 400)
        details = res.data["error"]["details"]
        self.assertIn("gstin", details)
        self.assertIn("fssai_license", details)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.gstin, "")

    def test_unregistered_needs_no_gstin_and_refuses_one(self):
        """shop-profile.md § Regimes: not GST registered = no GSTIN anywhere on the bill."""
        base = {
            "legal_name": "Prof Cafe",
            "fssai_license": "11223344556677",
            "state_code": "32",
            "address_line1": "Broadway",
        }
        res = self.client.patch(
            "/api/v1/tenant/settings/", {**base, "tax_regime": "unregistered"}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["missing"], [])  # GSTIN not needed
        # A GSTIN means the shop is registered: refused while unregistered.
        res = self.client.patch("/api/v1/tenant/settings/", {"gstin": KL_GSTIN}, format="json", **self.h)
        self.assertEqual(res.status_code, 400)
        self.assertIn("not GST registered", res.data["error"]["details"]["gstin"])
        branch = ensure_default_branch(tenant=self.tenant)
        res = self.client.patch(
            f"/api/v1/branches/{branch.id}/", {"gstin": KL_GSTIN}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("gstin", res.data["error"]["details"])

        # Registered shop with a GSTIN: switching needs the GSTIN cleared in the same save.
        self.tenant.refresh_from_db()
        self.tenant.tax_regime, self.tenant.gstin = "regular", KL_GSTIN
        self.tenant.save()
        res = self.client.patch(
            "/api/v1/tenant/settings/", {"tax_regime": "unregistered"}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("gstin", res.data["error"]["details"])
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.tax_regime, "regular")
        res = self.client.patch(
            "/api/v1/tenant/settings/", {"tax_regime": "unregistered", "gstin": ""}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["tax_regime"], "unregistered")

        # A branch with its own GSTIN blocks the switch.
        self.tenant.refresh_from_db()
        self.tenant.tax_regime = "regular"
        self.tenant.save()
        branch.gstin = KL_GSTIN
        branch.save()
        res = self.client.patch(
            "/api/v1/tenant/settings/", {"tax_regime": "unregistered"}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("branch", res.data["error"]["details"]["tax_regime"])

    def test_waiters_can_bill_still_works_and_cashier_cannot_write(self):
        res = self.client.patch("/api/v1/tenant/settings/", {"waiters_can_bill": False}, format="json", **self.h)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data["data"]["waiters_can_bill"])
        cashier = User.objects.create_user(
            login_name="cash1", password="pass12345", tenant=self.tenant, role=User.Role.CASHIER
        )
        h = {"HTTP_X_TENANT_SLUG": "profcafe", "HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=cashier).key}"}
        self.assertEqual(self.client.get("/api/v1/tenant/settings/", **h).status_code, 200)
        res = self.client.patch("/api/v1/tenant/settings/", {"legal_name": "Hack"}, format="json", **h)
        self.assertEqual(res.status_code, 403)

    def test_branch_overrides_and_resolve_supplier(self):
        t = self.tenant
        t.gstin, t.state_code, t.fssai_license, t.phone = KL_GSTIN, "32", "11223344556677", "0484 111"
        t.save()
        branch = ensure_default_branch(tenant=t)
        res = self.client.patch(
            f"/api/v1/branches/{branch.id}/", {"gstin": "32ABCDE1234F1Z8"}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 400)
        res = self.client.patch(
            f"/api/v1/branches/{branch.id}/",
            {"gstin": KA_GSTIN, "fssai_license": "22334455667788", "address": "Indiranagar\nBengaluru"},
            format="json", **self.h,
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["state_code"], "29")
        branch.refresh_from_db()
        sup = resolve_supplier(t, branch)
        self.assertEqual(sup["gstin"], KA_GSTIN)
        self.assertEqual(sup["state_code"], "29")
        self.assertEqual(sup["fssai_license"], "22334455667788")
        self.assertEqual(sup["address_lines"], ["Indiranagar", "Bengaluru"])
        self.assertEqual(sup["phone"], "0484 111")  # inherited
        self.assertEqual(resolve_supplier(t, None)["gstin"], KL_GSTIN)

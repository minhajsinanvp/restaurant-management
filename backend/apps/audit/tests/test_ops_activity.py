"""Superadmin Activity ``GET /api/v1/ops/activity/`` (audit.md § Superadmin Activity)."""
from __future__ import annotations

from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.tests.base import ActivityBase
from apps.core.models import User

URL = "/api/v1/ops/activity/"


class OpsActivityTests(ActivityBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # A shop whose Audit log module is off: its log is still written and read here.
        cls.quiet = cls.make_shop("actquiet", "Quiet Cafe", features={"billing.pos"})
        cls.quiet_owner = User.objects.get(tenant=cls.quiet, email="owner@actquiet.test")

    def setUp(self):
        self.api = self.client_for(self.ops)
        self.removal = self.mazak_removal()
        self.quiet_drawer = self.row("cash_drawer.open", tenant=self.quiet, actor=self.quiet_owner,
                                     payload={"reason": "Change"})
        self.kot = self.row("order.kot", actor=self.shabeer, object_type="Order", object_id=self.order.id,
                            payload={"order_id": str(self.order.id), "number": self.order.number,
                                     "table": "4", "add_on": True, "lines": [{"name": "Tea", "quantity": "1"}]})

    def get(self, query: str = "", status: int = 200):
        res = self.api.get(f"{URL}{query}")
        self.assertEqual(res.status_code, status, res.content)
        return res.json()

    def ids(self, body) -> set[str]:
        return {row["id"] for row in body["data"]}

    def test_only_the_platform_superuser(self):
        self.assertIn(self.client_for(self.owner, self.shop.slug).get(URL).status_code, (401, 403))
        self.assertIn(self.client_for(self.owner).get(URL).status_code, (401, 403))
        self.assertIn(self.client_for(self.siju).get(URL).status_code, (401, 403))
        from rest_framework.test import APIClient

        self.assertIn(APIClient().get(URL).status_code, (401, 403))

    def test_every_shop_today_including_audit_log_off(self):
        self.assertFalse(self.quiet.has_feature("reports.audit"))
        body = self.get()
        self.assertEqual(self.ids(body), {str(self.removal.id), str(self.quiet_drawer.id)})  # no KOT in All
        rows = {r["id"]: r for r in body["data"]}
        mazak = rows[str(self.removal.id)]
        self.assertEqual(mazak["shop"], {"id": str(self.shop.id), "name": "Mazak", "slug": self.slug,
                                         "currency_code": "INR", "audit_visible": True,
                                         "timezone": "Asia/Kolkata"})
        self.assertEqual(rows[str(self.quiet_drawer.id)]["shop"]["audit_visible"], False)
        self.assertEqual(mazak["who"], "Shabeer")
        self.assertEqual(mazak["text"], "removed 1× Peri peri alfaham mandhi (Quarter) from Table 4's bill")
        self.assertEqual(mazak["actor"]["id"], str(self.shabeer.id))
        self.assertEqual(mazak["approver"]["id"], str(self.siju.id))
        self.assertEqual(mazak["technical"]["action"], "invoice.remove_items")
        self.assertEqual(mazak["technical"]["object_id"], str(self.bill.id))
        self.assertEqual(mazak["technical"]["payload"]["removed_value"], "240.00")
        meta = body["meta"]
        self.assertEqual(meta["total"], 2)
        self.assertEqual(meta["counts"]["orders"], 1)
        self.assertEqual(meta["counts"]["all"], 2)
        self.assertEqual(meta["needs_look"]["count"], 1)
        self.assertEqual([r["id"] for r in meta["needs_look"]["rows"]], [str(self.quiet_drawer.id)])
        self.assertEqual(meta["needs_look"]["rows"][0]["needs_look"], "Drawer opened, no sale")
        shops = {s["slug"]: s for s in meta["shops"]}
        self.assertEqual(shops[self.slug]["audit_visible"], True)
        self.assertEqual(shops["actquiet"]["audit_visible"], False)
        self.assertNotIn(self.platform.slug, shops)
        self.assertNotIn("staff", meta)

    def test_shop_actor_kind_and_dates(self):
        body = self.get(f"?shop={self.quiet.id}")
        self.assertEqual(self.ids(body), {str(self.quiet_drawer.id)})
        self.assertEqual({s["id"] for s in body["meta"]["staff"]},
                         {str(u.id) for u in User.objects.filter(tenant=self.quiet)})
        self.assertIn(str(self.quiet_owner.id), {s["id"] for s in body["meta"]["staff"]})
        self.assertEqual(self.ids(self.get(f"?kind=orders")), {str(self.kot.id)})
        self.assertEqual(self.ids(self.get(f"?kind=voids")), {str(self.removal.id)})
        mine = self.get(f"?shop={self.shop.id}&actor={self.shabeer.id}&kind=money_lost")
        self.assertEqual(self.ids(mine), {str(self.removal.id)})
        self.assertEqual(mine["meta"]["counts"]["orders"], 1)  # counts ignore kind
        # Yesterday's row is not in today's default, but in an explicit range.
        AuditLog.objects.filter(pk=self.removal.pk).update(created_at=timezone.now() - timedelta(days=2))
        self.assertNotIn(str(self.removal.id), self.ids(self.get()))
        day = (timezone.now() - timedelta(days=2)).astimezone(timezone.get_fixed_timezone(330)).date()
        ranged = self.get(f"?from={day - timedelta(days=1)}&to={day + timedelta(days=1)}")
        self.assertIn(str(self.removal.id), self.ids(ranged))

    def test_bad_values_are_400(self):
        for query in ("?shop=nope", f"?shop={self.order.id}", "?from=31-10-2026", "?kind=bad",
                      f"?actor={self.shabeer.id}", f"?shop={self.quiet.id}&actor={self.shabeer.id}",
                      "?from=2026-10-30&to=2026-10-01", "?limit=x"):
            body = self.get(query, status=400)
            self.assertEqual(body["error"]["code"], "validation_error", query)

    def test_platform_and_deleted_shop_rows(self):
        profile = self.row("ops.biometric.profile_create", tenant=False, actor=self.ops,
                           object_type="DeviceProfile", payload={"code": "essl", "driver": "zk"})
        gone = self.row("tenant.delete", tenant=False, actor=self.ops, object_type="Tenant",
                        object_id="00000000-0000-4000-8000-0000000000dd",
                        payload={"slug": "oldcafe", "name": "Old Cafe", "status": "suspended", "deleted": {}})
        rows = {r["id"]: r for r in self.get()["data"]}
        self.assertIsNone(rows[str(profile.id)]["shop"])
        self.assertEqual(rows[str(profile.id)]["who"], "MeelMate")
        self.assertEqual(rows[str(gone.id)]["shop"], {
            "id": "00000000-0000-4000-8000-0000000000dd", "name": "Old Cafe", "slug": "oldcafe",
            "currency_code": None, "audit_visible": None, "timezone": None})
        self.assertEqual(rows[str(gone.id)]["text"], "deleted the shop Old Cafe (oldcafe)")
        # A deleted shop's older rows keep no tenant: tagged "Deleted shop", not left blank.
        orphan = self.row("invoice.payment", tenant=False, payload={"number": "BS2627-0003",
                                                                    "method": "cash", "amount": "24.00"})
        shop = {r["id"]: r for r in self.get()["data"]}[str(orphan.id)]["shop"]
        self.assertEqual(shop, {"id": None, "name": "Deleted shop", "slug": "", "currency_code": None,
                                "audit_visible": None, "timezone": None})

    def test_query_count_is_bounded(self):
        def count_for(n: int) -> int:
            AuditLog.objects.all().delete()
            inv = self.close_bill(f"M-{n}")
            for i in range(n):
                shop, actor = (self.shop, self.shabeer) if i % 2 else (self.quiet, self.quiet_owner)
                kind = i % 4
                if kind == 0:
                    self.mazak_removal()
                elif kind == 1:
                    self.row("invoice.payment", tenant=shop, actor=actor,
                             payload={"invoice_id": str(inv.id), "method": "upi", "amount": "5.00"})
                elif kind == 2:
                    self.row("catalog.item.update", tenant=shop, actor=actor,
                             payload={"name": "Tea", "changed": ["base_price"],
                                      "before": {"base_price": "1"}, "after": {"base_price": "2"}})
                else:
                    self.row("cash_drawer.open", tenant=shop, actor=actor, payload={})
            with CaptureQueriesContext(connection) as ctx:
                self.get("?page_size=50")
            return len(ctx.captured_queries)

        small, big = count_for(6), count_for(50)
        self.assertLessEqual(big, small + 2, (small, big))
        self.assertLessEqual(big, 25)

    def row(self, action, *, tenant=None, **kw):
        if tenant is False:  # a platform row: no shop
            from apps.audit.services import record_audit

            return record_audit(action=action, tenant=None, actor=kw.get("actor"),
                                object_type=kw.get("object_type", ""), object_id=str(kw.get("object_id", "")),
                                payload=kw.get("payload") or {})
        return super().row(action, tenant=tenant, **kw)


class ShopViewerJsonTests(ActivityBase):
    def test_shop_row_has_the_plain_fields(self):
        row = self.mazak_removal()
        body = self.client_for(self.owner, self.shop.slug).get("/api/v1/audit/logs/?kind=money_lost").json()
        got = next(r for r in body["data"] if r["id"] == str(row.id))
        self.assertEqual(got["money"]["delta"], "-240.00")

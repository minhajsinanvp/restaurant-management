"""Superadmin biometric API — biometric.md § Ops / superadmin API (2026-10-27)."""
from __future__ import annotations

from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.biometric.drivers import zk_adms
from apps.biometric.models import (
    AttendanceDevice,
    AttendanceEvent,
    DeviceCommand,
    DeviceProfile,
    DeviceRequestLog,
    DeviceUser,
)
from apps.biometric.services import claim_device
from apps.biometric.tests.test_biometric import make_shop
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, PlanFeature, User
from apps.core.services import ensure_platform_tenant

BASE = "/api/v1/ops/biometric"


class OpsBiometricTests(TestCase):
    def setUp(self):
        cache.clear()
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="ops@meelmate.in", password="ops-pass-12345", tenant=self.platform, login_name="ops"
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.ops).key}")
        self.shop_a = make_shop("ashop")
        self.shop_b = make_shop("bshop")

    def pending(self, serial: str) -> AttendanceDevice:
        res = APIClient().get(f"/iclock/cdata?SN={serial}")
        self.assertEqual(res.status_code, 403)
        return AttendanceDevice.objects.get(serial_number=serial)

    def patch(self, device, body):
        return self.client.patch(f"{BASE}/devices/{device.id}/", body, format="json")

    def actions(self, prefix="ops.biometric."):
        return list(AuditLog.objects.filter(action__startswith=prefix).order_by("created_at").values_list("action", "tenant_id"))

    # --- permissions ------------------------------------------------------------------------

    def test_shop_users_and_anonymous_are_refused(self):
        device = self.pending("JUNK0001")
        owner = User.objects.get(tenant=self.shop_a, login_name="owner")
        shop_client = APIClient()
        shop_client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=owner).key}")
        profile = DeviceProfile.objects.get(code="essl-zk-push")
        calls = [
            ("get", f"{BASE}/devices/"),
            ("get", f"{BASE}/devices/{device.id}/"),
            ("patch", f"{BASE}/devices/{device.id}/"),
            ("delete", f"{BASE}/devices/{device.id}/"),
            ("get", f"{BASE}/devices/{device.id}/log/"),
            ("get", f"{BASE}/devices/{device.id}/commands/"),
            ("post", f"{BASE}/devices/{device.id}/commands/"),
            ("get", f"{BASE}/profiles/"),
            ("post", f"{BASE}/profiles/"),
            ("patch", f"{BASE}/profiles/{profile.id}/"),
            ("delete", f"{BASE}/profiles/{profile.id}/"),
        ]
        for method, url in calls:
            with self.subTest(method=method, url=url):
                self.assertEqual(getattr(shop_client, method)(url, {}, format="json").status_code, 403)
                self.assertEqual(getattr(shop_client, method)(url, {}, format="json", HTTP_X_TENANT_SLUG="ashop").status_code, 403)
                self.assertEqual(getattr(APIClient(), method)(url, {}, format="json").status_code, 401)
        self.assertTrue(AttendanceDevice.objects.filter(pk=device.pk).exists())
        self.assertTrue(DeviceProfile.objects.filter(pk=profile.pk).exists())

    # --- list / detail ----------------------------------------------------------------------

    def test_list_pending_first_then_shop_with_counts_and_filters(self):
        b = claim_device(tenant=self.shop_b, serial="BDEV0001", label="Back door")
        a = claim_device(tenant=self.shop_a, serial="ADEV0001", label="Counter")
        junk = self.pending("ZZPEND01")
        PlanFeature.objects.filter(plan=self.shop_b.plan, feature_key="hr.biometric").update(enabled=False)
        # a: 1 queued claim command + 1 more; 3 recent punches + 1 old → counts must not multiply
        DeviceCommand.objects.create(device=a, kind="check")
        now = timezone.now()
        for i, age in enumerate((1, 2, 3, 9)):
            AttendanceEvent.objects.create(
                tenant=self.shop_a, device=a, device_serial=a.serial_number, device_user_id=str(i),
                punch_at=now - timedelta(days=age), status="unlinked",
            )

        rows = self.client.get(f"{BASE}/devices/").data["data"]
        self.assertEqual([r["serial_number"] for r in rows], ["ZZPEND01", "ADEV0001", "BDEV0001"])
        by_serial = {r["serial_number"]: r for r in rows}
        self.assertIsNone(by_serial["ZZPEND01"]["tenant"])
        self.assertEqual(by_serial["ADEV0001"]["tenant"], {"id": str(self.shop_a.id), "slug": "ashop", "name": "Ashop", "feature_on": True})
        self.assertFalse(by_serial["BDEV0001"]["tenant"]["feature_on"])
        self.assertEqual((by_serial["ADEV0001"]["pending_commands"], by_serial["ADEV0001"]["punches_7d"]), (2, 3))
        self.assertEqual((by_serial["BDEV0001"]["pending_commands"], by_serial["BDEV0001"]["punches_7d"]), (1, 0))
        for key in ("overrides", "apply_from", "created_at", "online", "profile", "branch", "info"):
            self.assertIn(key, rows[0])

        def serials(query):
            return [r["serial_number"] for r in self.client.get(f"{BASE}/devices/{query}").data["data"]]

        self.assertEqual(serials("?status=pending"), ["ZZPEND01"])
        self.assertEqual(serials("?status=active"), ["ADEV0001", "BDEV0001"])
        self.assertEqual(serials("?q=bshop"), ["BDEV0001"])
        self.assertEqual(serials("?q=counter"), ["ADEV0001"])
        self.assertEqual(serials("?q=zzpend"), ["ZZPEND01"])
        self.assertEqual(self.client.get(f"{BASE}/devices/?status=gone").status_code, 400)

        detail = self.client.get(f"{BASE}/devices/{a.id}/").data["data"]
        self.assertEqual(detail["effective_settings"]["commands_per_poll"], 1)
        self.assertEqual(detail["effective_settings"]["options"]["Delay"], "30")
        self.assertEqual((detail["device_users"], detail["att_stamp"], detail["op_stamp"]), (0, "", ""))
        self.assertEqual(self.client.get(f"{BASE}/devices/{junk.id}/").data["data"]["status"], "pending")
        self.assertEqual(self.client.get(f"{BASE}/devices/00000000-0000-0000-0000-000000000000/").status_code, 404)

    # --- claim / release / assign ---------------------------------------------------------

    def test_claim_pending_device_for_a_shop_even_with_the_module_off(self):
        device = self.pending("PEND0001")
        PlanFeature.objects.filter(plan=self.shop_a.plan, feature_key="hr.biometric").update(enabled=False)
        branch = ensure_default_branch(tenant=self.shop_a)
        res = self.patch(device, {"tenant_id": str(self.shop_a.id), "branch_id": str(branch.id), "label": "Kitchen"})
        self.assertEqual(res.status_code, 200, res.data)
        row = res.data["data"]
        self.assertEqual((row["status"], row["label"], row["branch"]["id"]), ("active", "Kitchen", str(branch.id)))
        self.assertFalse(row["tenant"]["feature_on"])
        device.refresh_from_db()
        self.assertEqual(device.tenant_id, self.shop_a.id)
        self.assertIsNotNone(device.claimed_at)
        self.assertEqual(device.apply_from, device.claimed_at)
        cmd = DeviceCommand.objects.get(device=device)
        self.assertEqual((cmd.kind, cmd.created_by_id), ("query_users", self.ops.id))
        self.assertIn(("ops.biometric.device_claim", self.shop_a.id), self.actions())
        # The device stays refused until the shop's module is on.
        self.assertEqual(APIClient().get("/iclock/cdata?SN=PEND0001").status_code, 403)
        PlanFeature.objects.filter(plan=self.shop_a.plan, feature_key="hr.biometric").update(enabled=True)
        self.assertEqual(APIClient().get("/iclock/cdata?SN=PEND0001").status_code, 200)

    def test_unknown_or_platform_shop_is_404(self):
        device = self.pending("PEND0002")
        self.assertEqual(self.patch(device, {"tenant_id": "00000000-0000-0000-0000-000000000000"}).status_code, 404)
        self.assertEqual(self.patch(device, {"tenant_id": str(self.platform.id)}).status_code, 404)
        device.refresh_from_db()
        self.assertIsNone(device.tenant_id)

    def test_release_keeps_punches_with_the_shop(self):
        device = claim_device(tenant=self.shop_a, serial="ADEV0002", label="Counter")
        DeviceUser.objects.create(device=device, device_user_id="7", name="RAJU")
        AttendanceEvent.objects.create(
            tenant=self.shop_a, device=device, device_serial=device.serial_number, device_user_id="7", punch_at=timezone.now()
        )
        res = self.patch(device, {"tenant_id": None})
        self.assertEqual(res.status_code, 200, res.data)
        row = res.data["data"]
        self.assertEqual((row["status"], row["tenant"], row["label"], row["branch"]), ("pending", None, "", None))
        ev = AttendanceEvent.objects.get()
        self.assertEqual((ev.tenant_id, ev.device_id), (self.shop_a.id, None))
        self.assertFalse(DeviceCommand.objects.filter(device=device).exists())
        self.assertFalse(DeviceUser.objects.filter(device=device).exists())
        self.assertIn(("ops.biometric.device_release", self.shop_a.id), self.actions())
        # Releasing a pending device again is a no-op.
        self.assertEqual(self.patch(device, {"tenant_id": None}).status_code, 200)

    def test_device_in_another_shop_needs_release_first(self):
        device = claim_device(tenant=self.shop_a, serial="ADEV0003", label="Counter")
        res = self.patch(device, {"tenant_id": str(self.shop_b.id), "label": "Moved"})
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "release_first"))
        device.refresh_from_db()
        self.assertEqual((device.tenant_id, device.label), (self.shop_a.id, "Counter"))
        same = self.patch(device, {"tenant_id": str(self.shop_a.id)})
        self.assertEqual(same.status_code, 200)
        self.assertEqual(DeviceCommand.objects.filter(device=device).count(), 1)  # not re-claimed

    def test_branch_rules(self):
        device = claim_device(tenant=self.shop_a, serial="ADEV0004")
        other_branch = ensure_default_branch(tenant=self.shop_b)
        res = self.patch(device, {"branch_id": str(other_branch.id), "label": "Should not stick"})
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        self.assertIn("branch_id", res.data["error"]["details"])
        device.refresh_from_db()
        self.assertEqual((device.branch_id, device.label), (None, ""))

        closed = Branch.objects.create(tenant=self.shop_a, code="old", name="Old", is_active=False)
        self.assertEqual(self.patch(device, {"branch_id": str(closed.id)}).status_code, 400)
        mine = ensure_default_branch(tenant=self.shop_a)
        self.assertEqual(self.patch(device, {"branch_id": str(mine.id)}).data["data"]["branch"]["id"], str(mine.id))
        self.assertIsNone(self.patch(device, {"branch_id": None}).data["data"]["branch"])

        pending = self.pending("PEND0003")
        self.assertEqual(self.patch(pending, {"branch_id": str(mine.id)}).status_code, 400)
        # Releasing with a branch in the same request is refused (no shop after the release).
        self.assertEqual(self.patch(device, {"tenant_id": None, "branch_id": str(mine.id)}).status_code, 400)
        device.refresh_from_db()
        self.assertEqual(device.tenant_id, self.shop_a.id)

    def test_profile_switch_same_driver_only(self):
        device = claim_device(tenant=self.shop_a, serial="ADEV0005")
        DeviceProfile.objects.create(code="essl-fw6", name="eSSL firmware 6", driver="zk_adms", settings={"options": {"Delay": "10"}})
        DeviceProfile.objects.create(code="hik-face", name="Hikvision", driver="hik_isapi")  # future driver
        self.assertEqual(self.patch(device, {"profile_code": "nope"}).status_code, 400)
        res = self.patch(device, {"profile_code": "hik-face"})
        self.assertEqual((res.status_code, list(res.data["error"]["details"])), (400, ["profile_code"]))
        ok = self.patch(device, {"profile_code": "essl-fw6"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data["data"]["profile"]["code"], "essl-fw6")
        self.assertEqual(ok.data["data"]["effective_settings"]["options"]["Delay"], "10")
        update = AuditLog.objects.filter(action="ops.biometric.device_update").latest("created_at")
        self.assertEqual((update.tenant_id, update.payload["changed"]), (self.shop_a.id, ["profile"]))

    def test_overrides_validation_and_clear(self):
        device = claim_device(tenant=self.shop_a, serial="ADEV0006", label="Counter")
        bad = self.patch(device, {"overrides": {"commands_per_poll": 0, "bogus": 1}, "label": "Changed"})
        self.assertEqual((bad.status_code, bad.data["error"]["code"]), (400, "validation_error"))
        messages = bad.data["error"]["details"]["overrides"]
        self.assertTrue(any(m.startswith("commands_per_poll") for m in messages), messages)
        self.assertTrue(any(m.startswith("bogus") for m in messages), messages)
        self.assertEqual(self.patch(device, {"overrides": "Delay=10"}).status_code, 400)
        self.assertEqual(self.patch(device, {"overrides": {"options": {"Delay": "1\r\nX=1"}}}).status_code, 400)
        device.refresh_from_db()
        self.assertEqual((device.overrides, device.label), ({}, "Counter"))

        ok = self.patch(device, {"overrides": {"options": {"Delay": "10", "ServerTime": None}, "line_ending": "\n"}})
        self.assertEqual(ok.status_code, 200, ok.data)
        eff = ok.data["data"]["effective_settings"]
        self.assertEqual((eff["options"]["Delay"], eff["line_ending"]), ("10", "\n"))
        self.assertNotIn("ServerTime", eff["options"])
        cleared = self.patch(device, {"overrides": {}})
        self.assertEqual(cleared.data["data"]["overrides"], {})
        self.assertEqual(cleared.data["data"]["effective_settings"], zk_adms.DEFAULTS)

    def test_status_only_for_a_device_in_a_shop(self):
        pending = self.pending("PEND0004")
        self.assertEqual(self.patch(pending, {"status": "active"}).status_code, 400)
        self.assertEqual(self.patch(pending, {"status": "pending"}).status_code, 400)
        device = claim_device(tenant=self.shop_a, serial="ADEV0007")
        self.assertEqual(self.patch(device, {"status": "disabled"}).data["data"]["status"], "disabled")
        self.assertEqual(APIClient().get("/iclock/cdata?SN=ADEV0007").status_code, 403)
        self.assertEqual(self.patch(device, {"status": "active"}).data["data"]["status"], "active")

    def test_delete_only_pending_devices(self):
        junk = self.pending("JUNK0002")
        DeviceRequestLog.objects.create(device=junk, serial="JUNK0002", method="GET", path="/iclock/cdata", response_status=403)
        in_use = claim_device(tenant=self.shop_a, serial="ADEV0008")
        res = self.client.delete(f"{BASE}/devices/{in_use.id}/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "device_in_use"))
        self.assertTrue(AttendanceDevice.objects.filter(pk=in_use.pk).exists())
        gone = self.client.delete(f"{BASE}/devices/{junk.id}/")
        self.assertEqual(gone.status_code, 200)
        self.assertEqual(gone.data["data"], {"id": str(junk.id), "deleted": True})
        self.assertFalse(AttendanceDevice.objects.filter(pk=junk.pk).exists())
        # Its debug log (incl. the refused handshake) stays, unlinked, until the 7-day purge.
        logs = DeviceRequestLog.objects.filter(serial="JUNK0002")
        self.assertEqual((logs.count(), logs.filter(device__isnull=True).count()), (2, 2))
        self.assertIn(("ops.biometric.device_delete", None), self.actions())

    # --- log / commands -------------------------------------------------------------------

    def test_log_newest_first_with_limit(self):
        device = claim_device(tenant=self.shop_a, serial="ADEV0009")
        for i in range(5):
            DeviceRequestLog.objects.create(
                device=device, serial=device.serial_number, method="GET", path=f"/iclock/{i}", response_status=200
            )
        rows = self.client.get(f"{BASE}/devices/{device.id}/log/").data["data"]
        self.assertEqual([r["path"] for r in rows], [f"/iclock/{i}" for i in (4, 3, 2, 1, 0)])
        self.assertEqual(set(rows[0]), {"id", "created_at", "serial", "method", "path", "query", "body", "response_status", "response_body", "ip"})
        self.assertEqual(len(self.client.get(f"{BASE}/devices/{device.id}/log/?limit=2").data["data"]), 2)
        self.assertEqual(len(self.client.get(f"{BASE}/devices/{device.id}/log/?limit=9999").data["data"]), 5)
        self.assertEqual(self.client.get(f"{BASE}/devices/{device.id}/log/?limit=x").status_code, 400)
        self.assertEqual(self.client.get(f"{BASE}/devices/{device.id}/log/?limit=0").status_code, 400)

    def test_commands_only_for_active_devices_in_a_shop(self):
        pending = self.pending("PEND0005")
        res = self.client.post(f"{BASE}/devices/{pending.id}/commands/", {"kind": "info"}, format="json")
        self.assertEqual(res.status_code, 400)
        device = claim_device(tenant=self.shop_a, serial="ADEV0010")
        url = f"{BASE}/devices/{device.id}/commands/"
        self.assertEqual(self.client.post(url, {"kind": "push_staff"}, format="json").status_code, 400)
        ok = self.client.post(url, {"kind": "info"}, format="json")
        self.assertEqual((ok.status_code, ok.data["data"]), (201, {"queued": 1}))
        self.assertEqual([c["kind"] for c in self.client.get(url).data["data"]], ["info", "query_users"])
        self.assertIn(("ops.biometric.device_command", self.shop_a.id), self.actions())
        device.status = AttendanceDevice.Status.DISABLED
        device.save()
        self.assertEqual(self.client.post(url, {"kind": "reboot"}, format="json").status_code, 400)

    # --- profiles -------------------------------------------------------------------------

    def test_profiles_crud_and_default_flip(self):
        listed = self.client.get(f"{BASE}/profiles/").data["data"]
        seeded = next(p for p in listed if p["code"] == "essl-zk-push")
        self.assertTrue(seeded["is_default"])
        self.assertEqual(seeded["defaults"], zk_adms.DEFAULTS)
        self.assertEqual(seeded["driver_label"], "eSSL / ZKTeco push (ADMS)")
        claim_device(tenant=self.shop_a, serial="ADEV0011")
        self.assertEqual(
            next(p for p in self.client.get(f"{BASE}/profiles/").data["data"] if p["code"] == "essl-zk-push")["device_count"], 1
        )

        bad = self.client.post(
            f"{BASE}/profiles/", {"code": "fw6", "name": "Fw 6", "driver": "zk_adms", "settings": {"command_max_attempts": 99}}, format="json"
        )
        self.assertEqual((bad.status_code, bad.data["error"]["code"]), (400, "validation_error"))
        self.assertIn("settings", bad.data["error"]["details"])
        self.assertEqual(
            self.client.post(f"{BASE}/profiles/", {"code": "x1", "name": "X", "driver": "hik_isapi"}, format="json").status_code, 400
        )
        dup = self.client.post(f"{BASE}/profiles/", {"code": "essl-zk-push", "name": "Dup", "driver": "zk_adms"}, format="json")
        self.assertEqual((dup.status_code, list(dup.data["error"]["details"])), (400, ["code"]))

        made = self.client.post(
            f"{BASE}/profiles/",
            {"code": "fw6", "name": "Firmware 6", "driver": "zk_adms", "settings": {"options": {"Delay": "10"}}, "is_default": True},
            format="json",
        )
        self.assertEqual(made.status_code, 201, made.data)
        new = made.data["data"]
        self.assertEqual((new["is_default"], new["device_count"], new["settings"]), (True, 0, {"options": {"Delay": "10"}}))
        self.assertFalse(DeviceProfile.objects.get(code="essl-zk-push").is_default)  # flipped
        self.assertEqual(DeviceProfile.objects.filter(driver="zk_adms", is_default=True).count(), 1)
        # New pending devices get the new default.
        self.assertEqual(self.pending("PEND0006").profile.code, "fw6")

        url_old = f"{BASE}/profiles/{seeded['id']}/"
        url_new = f"{BASE}/profiles/{new['id']}/"
        self.assertEqual(self.client.patch(url_new, {"code": "renamed"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url_new, {"driver": "hik_isapi"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url_new, {"code": "fw6", "name": "Fw 6 (Kochi)"}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(url_new, {"is_default": False}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url_new, {"settings": {"online_window_seconds": 5}}, format="json").status_code, 400)
        patched = self.client.patch(url_new, {"settings": {"online_window_seconds": 900}, "notes": "Kochi units"}, format="json")
        self.assertEqual((patched.data["data"]["settings"], patched.data["data"]["notes"]), ({"online_window_seconds": 900}, "Kochi units"))

        back = self.client.patch(url_old, {"is_default": True}, format="json")
        self.assertTrue(back.data["data"]["is_default"])
        self.assertFalse(DeviceProfile.objects.get(code="fw6").is_default)

        # Delete: the default and a profile in use are refused; an unused one goes.
        self.assertEqual(self.client.delete(url_old).data["error"]["code"], "profile_in_use")
        self.assertEqual(self.client.delete(url_new).data["error"]["code"], "profile_in_use")  # PEND0006 uses it
        AttendanceDevice.objects.filter(serial_number="PEND0006").delete()
        self.assertEqual(self.client.delete(url_new).data["data"], {"id": new["id"], "deleted": True})
        self.assertFalse(DeviceProfile.objects.filter(code="fw6").exists())
        actions = [a for a, _ in self.actions("ops.biometric.profile_")]
        self.assertEqual(
            actions,
            ["ops.biometric.profile_create", "ops.biometric.profile_update", "ops.biometric.profile_update",
             "ops.biometric.profile_update", "ops.biometric.profile_delete"],
        )

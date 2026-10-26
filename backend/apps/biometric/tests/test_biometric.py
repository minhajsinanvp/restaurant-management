"""Biometric attendance — docs/v2/types/biometric.md."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.biometric.config import effective_settings
from apps.biometric.drivers import zk_adms
from apps.biometric.models import (
    AttendanceDevice,
    AttendanceEvent,
    DeviceCommand,
    DeviceProfile,
    DeviceRequestLog,
    DeviceUser,
)
from apps.biometric.services import claim_device, process_pending, set_device_user_id
from apps.core.models import PlanFeature, StaffShift, User
from apps.core.services import provision_trial_tenant

IST = ZoneInfo("Asia/Kolkata")
SN = "TEST2C18456001"


def make_shop(slug: str, *, biometric: bool = True):
    tenant = provision_trial_tenant(
        slug=slug, name=slug.title(), owner_username="owner", password="pass12345", seed_demo=False
    )
    if biometric:
        PlanFeature.objects.update_or_create(
            plan=tenant.plan, feature_key="hr.biometric", defaults={"enabled": True}
        )
    return tenant


def local(y, mo, d, h, mi, s=0) -> datetime:
    return datetime(y, mo, d, h, mi, s, tzinfo=IST)


class DriverTests(TestCase):
    def test_handshake_uses_profile_and_device_overrides(self):
        tenant = make_shop("drvshop")
        device = claim_device(tenant=tenant, serial=SN)
        device.profile.settings = {"options": {"Delay": "10", "TimeZone": "{tz_minutes}"}}
        device.profile.save()
        device.overrides = {"options": {"ServerTime": None}, "line_ending": "\n"}
        device.save()
        cfg = effective_settings(device)
        text = zk_adms.handshake(SN, cfg, {"att_stamp": "0", "op_stamp": "0", "tz_minutes": 330})
        lines = text.split("\n")
        self.assertEqual(lines[0], f"GET OPTION FROM: {SN}")
        self.assertIn("Delay=10", lines)
        self.assertIn("TimeZone=330", lines)
        self.assertIn("TransFlag=1111000000", lines)
        self.assertFalse(any(line.startswith("ServerTime=") for line in lines))
        # default key order is kept; new keys go last
        self.assertLess(lines.index("Stamp=0"), lines.index("Delay=10"))
        self.assertEqual(lines[-2], "TimeZone=330")

    def test_parse_attlog_keeps_ids_as_text_and_skips_bad_lines(self):
        body = "007\t2026-10-14 09:00:05\t0\t1\t0\t0\t0\n" "x y\tnot-a-date\n" "\n" "12\t2026-10-14 18:01:00\n"
        punches, skipped = zk_adms.parse_attlog(body)
        self.assertEqual([p.device_user_id for p in punches], ["007", "12"])
        self.assertEqual(punches[0].status_code, 0)
        self.assertEqual(punches[0].verify_code, 1)
        self.assertIsNone(punches[1].status_code)
        self.assertEqual(skipped, 1)

    def test_parse_users_drops_fingerprint_lines(self):
        body = (
            "USER PIN=7\tName=RAJU\tPri=0\tPasswd=\tCard=\tGrp=1\n"
            "FP PIN=7\tFID=6\tSize=1024\tValid=1\tTMP=ABCDEF==\n"
            "OPLOG 4\t0\t2026-10-14 09:00:00\t0\t0\t0\t0\n"
            "PIN=8\tName=Anu\n"
        )
        self.assertEqual(zk_adms.parse_users(body), [("7", "RAJU"), ("8", "Anu")])

    def test_command_values_cannot_inject_fields_or_commands(self):
        wire = zk_adms.render_command(
            5, "push_user", {"pin": "7", "name": "Raju\tPri=14\nC:6:DATA DEL_USER PIN=1"}, zk_adms.DEFAULTS
        )
        self.assertTrue(wire.startswith("C:5:DATA UPDATE USERINFO PIN=7\tName=RajuPri=14C:6:DAT"))
        self.assertNotIn("\n", wire)
        self.assertIn("\tPri=0\t", wire)

    def test_parse_command_results(self):
        body = "ID=5&Return=0&CMD=DATA\r\nID=6&Return=-1002&CMD=INFO\nbad line\n"
        self.assertEqual(zk_adms.parse_command_results(body), [(5, 0), (6, -1002)])


class IclockTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = make_shop("punchcafe")
        self.client = APIClient()
        self.staff = User.objects.create_user(
            tenant=self.tenant, login_name="raju", password="pass12345", role=User.Role.WAITER
        )

    def _claim(self, apply_from=None):
        device = claim_device(tenant=self.tenant, serial=SN, label="Counter")
        device.apply_from = apply_from or local(2026, 10, 1, 0, 0)
        device.save(update_fields=["apply_from"])
        return device

    def _upload(self, body: str, *, table="ATTLOG", stamp="100", serial=SN):
        return self.client.generic(
            "POST",
            f"/iclock/cdata?SN={serial}&table={table}&Stamp={stamp}",
            body.encode(),
            content_type="text/plain",
        )

    def test_unknown_serial_becomes_pending_and_is_refused(self):
        res = self.client.get(f"/iclock/cdata?SN={SN.lower()}&options=all&pushver=2.0.36")
        self.assertEqual(res.status_code, 403)
        device = AttendanceDevice.objects.get(serial_number=SN)
        self.assertIsNone(device.tenant_id)
        self.assertEqual(device.status, AttendanceDevice.Status.PENDING)
        self.assertIsNotNone(device.last_seen_at)
        self.assertEqual(device.profile.code, "essl-zk-push")
        self.client.get(f"/iclock/cdata?SN={SN}")
        self.assertEqual(AttendanceDevice.objects.count(), 1)
        self.assertEqual(self._upload("1\t2026-10-14 09:00:00").status_code, 403)
        self.assertFalse(AttendanceEvent.objects.exists())
        self.assertEqual(self.client.get("/iclock/cdata").status_code, 400)

    def test_handshake_after_claim(self):
        self._claim()
        res = self.client.get(f"/iclock/cdata?SN={SN}&options=all&pushver=2.0.36&language=69")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "text/plain")
        text = res.content.decode()
        self.assertTrue(text.startswith(f"GET OPTION FROM: {SN}\r\n"))
        self.assertIn("\r\nStamp=0\r\n", text)
        self.assertRegex(text, r"ServerTime=\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\r\n$")
        device = AttendanceDevice.objects.get(serial_number=SN)
        self.assertEqual(device.info["pushver"], "2.0.36")
        self.assertTrue(DeviceRequestLog.objects.filter(device=device, path="/iclock/cdata").exists())

    def test_feature_off_and_disabled_are_refused(self):
        device = self._claim()
        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="hr.biometric").update(enabled=False)
        self.assertEqual(self.client.get(f"/iclock/cdata?SN={SN}").status_code, 403)
        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="hr.biometric").update(enabled=True)
        device.status = AttendanceDevice.Status.DISABLED
        device.save()
        self.assertEqual(self.client.get(f"/iclock/cdata?SN={SN}").status_code, 403)

    def test_toggle_opens_and_closes_shift(self):
        self._claim()
        set_device_user_id(tenant=self.tenant, user=self.staff, device_user_id="7")
        res = self._upload("7\t2026-10-14 09:00:00\t0\t1\t0\t0\t0\n7\t2026-10-14 09:00:40\t0\t1\t0\t0\t0\n")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, b"OK")
        shift = StaffShift.objects.get(user=self.staff)
        self.assertEqual(shift.clocked_in_at, local(2026, 10, 14, 9, 0))
        self.assertEqual(shift.source, StaffShift.Source.BIOMETRIC)
        self.assertIsNone(shift.clocked_out_at)
        statuses = list(AttendanceEvent.objects.order_by("punch_at").values_list("status", flat=True))
        self.assertEqual(statuses, ["applied", "duplicate"])

        self._upload("7\t2026-10-14 18:30:00\t1\t1\t0\t0\t0\n", stamp="101")
        shift.refresh_from_db()
        self.assertEqual(shift.clocked_out_at, local(2026, 10, 14, 18, 30))
        out = AttendanceEvent.objects.get(punch_at=local(2026, 10, 14, 18, 30))
        self.assertEqual((out.action, out.shift_id), ("out", shift.id))
        device = AttendanceDevice.objects.get(serial_number=SN)
        self.assertEqual(device.att_stamp, "101")
        self.assertEqual(device.last_punch_at, local(2026, 10, 14, 18, 30))

        # The device re-sends after a reconnect: nothing changes.
        self._upload("7\t2026-10-14 18:30:00\t1\t1\t0\t0\t0\n")
        self.assertEqual(AttendanceEvent.objects.count(), 3)
        self.assertEqual(StaffShift.objects.filter(user=self.staff).count(), 1)

    def test_unlinked_punch_is_replayed_when_device_id_is_set(self):
        self._claim()
        self._upload("9\t2026-10-14 09:00:00\n")
        ev = AttendanceEvent.objects.get()
        self.assertEqual(ev.status, AttendanceEvent.Status.UNLINKED)
        replayed = set_device_user_id(tenant=self.tenant, user=self.staff, device_user_id="9")
        self.assertEqual(replayed, 1)
        ev.refresh_from_db()
        self.assertEqual((ev.status, ev.action, ev.user_id), ("applied", "in", self.staff.id))

    def test_history_future_out_of_order_and_stale_shift(self):
        self._claim(apply_from=local(2026, 10, 20, 0, 0))
        set_device_user_id(tenant=self.tenant, user=self.staff, device_user_id="7")
        future = (timezone.now() + timedelta(hours=2)).astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")
        self._upload(f"7\t2026-10-19 09:00:00\n7\t{future}\n7\t2026-10-21 09:00:00\n")
        by_day = {e.punch_at.astimezone(IST).day: e.status for e in AttendanceEvent.objects.all()}
        self.assertEqual(by_day[19], "history")
        self.assertEqual(by_day[21], "applied")
        self.assertIn("rejected", by_day.values())

        # Older than the open shift → out_of_order (history is never re-paired)
        self._upload("7\t2026-10-20 23:00:00\n")
        self.assertEqual(AttendanceEvent.objects.get(punch_at=local(2026, 10, 20, 23, 0)).status, "out_of_order")

        # Forgot to punch out: next punch 24 h later closes the old shift at its start, opens a new one.
        self._upload("7\t2026-10-22 09:00:00\n")
        old = StaffShift.objects.get(clocked_in_at=local(2026, 10, 21, 9, 0))
        self.assertEqual(old.clocked_out_at, old.clocked_in_at)
        self.assertIn("Auto-closed", old.note)
        new = StaffShift.objects.get(clocked_in_at=local(2026, 10, 22, 9, 0))
        self.assertIsNone(new.clocked_out_at)

    def test_inactive_staff_punch_is_rejected(self):
        self._claim()
        set_device_user_id(tenant=self.tenant, user=self.staff, device_user_id="7")
        self.staff.is_active = False
        self.staff.save()
        self._upload("7\t2026-10-14 09:00:00\n")
        self.assertEqual(AttendanceEvent.objects.get().status, "rejected")
        self.assertFalse(StaffShift.objects.exists())

    def test_operlog_updates_device_users_and_log_has_no_templates(self):
        device = self._claim()
        body = "USER PIN=7\tName=RAJU\tPri=0\nFP PIN=7\tFID=6\tSize=4\tValid=1\tTMP=SECRET==\n"
        res = self._upload(body, table="OPERLOG", stamp="55")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            list(DeviceUser.objects.filter(device=device).values_list("device_user_id", "name")), [("7", "RAJU")]
        )
        device.refresh_from_db()
        self.assertEqual(device.op_stamp, "55")
        log = DeviceRequestLog.objects.filter(device=device, method="POST").latest("id")
        self.assertNotIn("SECRET", log.body)
        self.assertIn("1 template line(s) dropped", log.body)
        # template-only tables are acknowledged and dropped
        self.assertEqual(self._upload("PIN=7\tFID=1\tTMP=XX\n", table="BIODATA").status_code, 200)

    def test_command_queue_one_per_poll_ack_and_expiry(self):
        device = self._claim()  # claim queues query_users
        set_device_user_id(tenant=self.tenant, user=self.staff, device_user_id="7")
        from apps.biometric.services import queue_push_staff

        self.assertEqual(queue_push_staff(device), 1)
        first = self.client.get(f"/iclock/getrequest?SN={SN}&INFO=Ver%208.0.4.2,3,3,120,192.168.1.201")
        query = DeviceCommand.objects.get(kind="query_users")
        self.assertEqual(first.content.decode(), f"C:{query.id}:DATA QUERY USERINFO\n")
        device.refresh_from_db()
        self.assertEqual(device.info["users"], 3)
        self.assertEqual(device.info["ip"], "192.168.1.201")
        # waiting for the ack: nothing else is sent
        self.assertEqual(self.client.get(f"/iclock/getrequest?SN={SN}").content, b"OK")

        ack = self.client.generic(
            "POST", f"/iclock/devicecmd?SN={SN}", f"ID={query.id}&Return=3&CMD=DATA".encode(), content_type="text/plain"
        )
        self.assertEqual(ack.content, b"OK")
        query.refresh_from_db()
        self.assertEqual((query.status, query.return_code), ("done", 3))

        push = DeviceCommand.objects.get(kind="push_user")
        wire = self.client.get(f"/iclock/getrequest?SN={SN}").content.decode()
        self.assertTrue(wire.startswith(f"C:{push.id}:DATA UPDATE USERINFO PIN=7\tName=raju\t"))
        self.client.get(f"/iclock/devicecmd?SN={SN}&ID={push.id}&Return=0")
        self.assertTrue(DeviceUser.objects.filter(device=device, device_user_id="7", name="raju").exists())

        reboot = DeviceCommand.objects.create(device=device, kind="reboot")
        for _ in range(3):
            self.client.get(f"/iclock/getrequest?SN={SN}")
            DeviceCommand.objects.filter(pk=reboot.pk).update(sent_at=timezone.now() - timedelta(minutes=5))
        self.client.get(f"/iclock/getrequest?SN={SN}")
        reboot.refresh_from_db()
        self.assertEqual((reboot.status, reboot.attempts), ("expired", 3))

    def test_ack_cannot_touch_another_devices_command(self):
        self._claim()
        other_shop = make_shop("othercafe")
        other = claim_device(tenant=other_shop, serial="OTHER12345")
        cmd = DeviceCommand.objects.get(device=other)
        self.client.generic(
            "POST", f"/iclock/devicecmd?SN={SN}", f"ID={cmd.id}&Return=0".encode(), content_type="text/plain"
        )
        cmd.refresh_from_db()
        self.assertEqual(cmd.status, "queued")

    @override_settings(MEELMATE_THROTTLE_RATES={"iclock": "2/min"})
    def test_rate_limited_per_ip(self):
        codes = [self.client.get(f"/iclock/getrequest?SN={SN}").status_code for _ in range(3)]
        self.assertEqual(codes[-1], 429)

    def test_iclock_is_exempt_from_https_redirect(self):
        self.assertTrue(any(re.search(p, "iclock/cdata") for p in settings.DEVICE_REDIRECT_EXEMPT))


class ShopApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = make_shop("apicafe")
        self.owner = User.objects.get(tenant=self.tenant, login_name="owner")
        self.waiter = User.objects.create_user(
            tenant=self.tenant, login_name="anu", password="pass12345", role=User.Role.WAITER
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.h = {"HTTP_X_TENANT_SLUG": "apicafe"}

    def test_claim_list_patch_and_release(self):
        self.client.get(f"/iclock/cdata?SN={SN}")  # device connects first → pending
        res = self.client.post(
            "/api/v1/biometric/devices/", {"serial_number": f" {SN.lower()} ", "label": "Counter"}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 201, res.data)
        row = res.data["data"]
        self.assertEqual((row["serial_number"], row["status"], row["label"]), (SN, "active", "Counter"))
        self.assertTrue(row["online"])
        self.assertEqual(row["pending_commands"], 1)  # query_users
        self.assertEqual(row["profile"]["code"], "essl-zk-push")

        again = self.client.post("/api/v1/biometric/devices/", {"serial_number": SN}, format="json", **self.h)
        self.assertEqual((again.status_code, again.data["error"]["code"]), (409, "serial_taken"))

        other = make_shop("rivalcafe")
        rival = User.objects.get(tenant=other, login_name="owner")
        c2 = APIClient()
        c2.force_authenticate(rival)
        taken = c2.post("/api/v1/biometric/devices/", {"serial_number": SN}, format="json", HTTP_X_TENANT_SLUG="rivalcafe")
        self.assertEqual(taken.status_code, 409)
        self.assertEqual(c2.get("/api/v1/biometric/devices/", HTTP_X_TENANT_SLUG="rivalcafe").data["data"], [])

        listed = self.client.get("/api/v1/biometric/devices/", **self.h).data["data"]
        self.assertEqual([d["serial_number"] for d in listed], [SN])

        device_id = row["id"]
        patched = self.client.patch(
            f"/api/v1/biometric/devices/{device_id}/", {"status": "disabled", "label": "Back door"}, format="json", **self.h
        )
        self.assertEqual((patched.data["data"]["status"], patched.data["data"]["label"]), ("disabled", "Back door"))

        claim = AttendanceDevice.objects.get(pk=device_id)
        AttendanceEvent.objects.create(
            tenant=self.tenant, device=claim, device_serial=SN, device_user_id="1", punch_at=timezone.now()
        )
        gone = self.client.delete(f"/api/v1/biometric/devices/{device_id}/", **self.h)
        self.assertEqual((gone.status_code, gone.data["data"]["released"]), (200, True))
        claim.refresh_from_db()
        self.assertEqual((claim.tenant_id, claim.status), (None, "pending"))
        ev = AttendanceEvent.objects.get()
        self.assertEqual((ev.tenant_id, ev.device_id), (self.tenant.id, None))
        self.assertFalse(DeviceCommand.objects.filter(device=claim).exists())

    def test_roles_and_feature_gate(self):
        waiter = APIClient()
        waiter.force_authenticate(self.waiter)
        self.assertEqual(waiter.get("/api/v1/biometric/devices/", **self.h).status_code, 403)
        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="hr.biometric").update(enabled=False)
        off = self.client.get("/api/v1/biometric/devices/", **self.h)
        self.assertEqual((off.status_code, off.data["error"]["code"]), (403, "feature_disabled"))

    def test_staff_device_ids_are_unique_per_shop(self):
        # 2026-10-27: an ID needs recorded consent (biometric.md § Staff consent, test_consent.py)
        ok = self.client.put(
            f"/api/v1/biometric/staff/{self.waiter.id}/", {"device_user_id": "7", "consent": True}, format="json", **self.h
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data["data"]["staff"]["device_user_id"], "7")
        self.assertIsNotNone(ok.data["data"]["staff"]["consent_at"])
        dup = self.client.put(
            f"/api/v1/biometric/staff/{self.owner.id}/", {"device_user_id": "7", "consent": True}, format="json", **self.h
        )
        self.assertEqual((dup.status_code, dup.data["error"]["code"]), (409, "device_id_taken"))
        bad = self.client.put(
            f"/api/v1/biometric/staff/{self.owner.id}/", {"device_user_id": "7 8", "consent": True}, format="json", **self.h
        )
        self.assertEqual(bad.status_code, 400)
        # another shop may reuse the same ID
        other = make_shop("twincafe")
        twin = User.objects.get(tenant=other, login_name="owner")
        set_device_user_id(tenant=other, user=twin, device_user_id="7")
        rows = self.client.get("/api/v1/biometric/staff/", **self.h).data["data"]
        self.assertEqual({r["username"]: r["device_user_id"] for r in rows}, {"anu": "7", "owner": ""})

    def test_commands_settings_and_events(self):
        device = claim_device(tenant=self.tenant, serial=SN)
        set_device_user_id(tenant=self.tenant, user=self.waiter, device_user_id="7")
        url = f"/api/v1/biometric/devices/{device.id}/commands/"
        push = self.client.post(url, {"kind": "push_staff"}, format="json", **self.h)
        self.assertEqual((push.status_code, push.data["data"]["queued"]), (201, 1))
        self.assertEqual(self.client.post(url, {"kind": "fetch_logs"}, format="json", **self.h).status_code, 400)
        fetch = self.client.post(url, {"kind": "fetch_logs", "from": "2026-10-20", "to": "2026-10-24"}, format="json", **self.h)
        self.assertEqual(fetch.status_code, 201)
        cmd = DeviceCommand.objects.get(kind="fetch_logs")
        self.assertEqual(cmd.payload, {"start": "2026-10-20 00:00:00", "end": "2026-10-24 23:59:59"})
        self.assertEqual(self.client.post(url, {"kind": "raw"}, format="json", **self.h).status_code, 400)
        kinds = [c["kind"] for c in self.client.get(url, **self.h).data["data"]]
        self.assertEqual(kinds, ["fetch_logs", "push_user", "query_users"])

        s = self.client.patch("/api/v1/biometric/settings/", {"double_tap_seconds": 300}, format="json", **self.h)
        self.assertEqual(
            s.data["data"],
            {"double_tap_seconds": 300, "max_shift_hours": 16, "work_start": None, "work_end": None,
             "late_grace_minutes": 0, "half_day_minutes": None},  # work hours: 2026-10-27
        )
        bad = self.client.patch("/api/v1/biometric/settings/", {"max_shift_hours": 40}, format="json", **self.h)
        self.assertEqual(bad.status_code, 400)

        for pin in ("7", "99"):
            AttendanceEvent.objects.create(
                tenant=self.tenant, device=device, device_serial=SN, device_user_id=pin, punch_at=timezone.now()
            )
        process_pending(self.tenant)
        unlinked = self.client.get("/api/v1/biometric/events/?status=unlinked", **self.h).data["data"]
        self.assertEqual([e["device_user_id"] for e in unlinked], ["99"])
        applied = self.client.get("/api/v1/biometric/events/?status=applied", **self.h).data["data"]
        self.assertEqual(applied[0]["user"]["username"], "anu")
        self.assertEqual(self.client.get("/api/v1/biometric/events/?device=nope", **self.h).status_code, 400)

    def test_default_profile_is_seeded(self):
        self.assertTrue(DeviceProfile.objects.filter(code="essl-zk-push", driver="zk_adms", is_default=True).exists())

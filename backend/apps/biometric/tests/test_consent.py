"""Staff consent (DPDP) for fingerprint device IDs — biometric.md § Staff consent (2026-10-27)."""
from __future__ import annotations

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.biometric.models import AttendanceEvent, StaffBiometricConsent
from apps.biometric.services import claim_device, set_device_user_id
from apps.biometric.tests.test_biometric import SN, local, make_shop
from apps.core.models import StaffShift, User


class ConsentApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = make_shop("consentcafe")
        self.owner = User.objects.get(tenant=self.tenant, login_name="owner")
        self.anu = User.objects.create_user(
            tenant=self.tenant, login_name="anu", password="pass12345", role=User.Role.WAITER
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.h = {"HTTP_X_TENANT_SLUG": "consentcafe"}

    def put(self, user, body, **kw):
        kw.setdefault("format", "json")
        return self.client.put(f"/api/v1/biometric/staff/{user.id}/", body, **kw, **self.h)

    def consent(self, user=None):
        return StaffBiometricConsent.objects.filter(user=user or self.anu).first()

    def audits(self, action):
        return list(AuditLog.objects.filter(action=action, object_id=str(self.anu.id)).order_by("created_at"))

    # --- the table in biometric.md, row by row -------------------------------------------

    def test_id_with_consent_true_records_consent_and_sets_id(self):
        res = self.put(self.anu, {"device_user_id": "7", "consent": True})
        self.assertEqual(res.status_code, 200, res.data)
        staff = res.data["data"]["staff"]
        self.assertEqual(staff["device_user_id"], "7")
        self.assertIsNotNone(staff["consent_at"])
        row = self.consent()
        self.assertEqual((row.tenant_id, row.recorded_by_id, row.withdrawn_at), (self.tenant.id, self.owner.id, None))
        self.anu.refresh_from_db()
        self.assertEqual(self.anu.biometric_ref, "7")
        given = self.audits("biometric.staff_consent")
        self.assertEqual([a.payload["consent"] for a in given], ["given"])
        self.assertEqual((given[0].tenant_id, given[0].actor_id), (self.tenant.id, self.owner.id))
        self.assertEqual(len(self.audits("biometric.staff_device_id")), 1)

        # Already active: consent: true again keeps the first record (no second "given").
        again = self.put(self.anu, {"device_user_id": "7", "consent": True})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(self.consent().given_at, row.given_at)
        self.assertEqual(len(self.audits("biometric.staff_consent")), 1)

    def test_id_without_consent_field_when_consent_active_sets_id(self):
        self.put(self.anu, {"device_user_id": "7", "consent": True})
        given_at = self.consent().given_at
        res = self.put(self.anu, {"device_user_id": "8"})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["staff"]["device_user_id"], "8")
        self.assertIsNotNone(res.data["data"]["staff"]["consent_at"])
        self.assertEqual(self.consent().given_at, given_at)
        self.assertEqual(len(self.audits("biometric.staff_consent")), 1)

    def test_id_without_consent_is_refused_with_consent_required(self):
        res = self.put(self.anu, {"device_user_id": "7"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "consent_required")
        self.assertEqual(
            res.data["error"]["message"], "Tick that the staff member agreed to use their fingerprint"
        )
        self.anu.refresh_from_db()
        self.assertEqual(self.anu.biometric_ref, "")
        self.assertIsNone(self.consent())
        self.assertEqual(self.audits("biometric.staff_device_id"), [])

    def test_id_with_consent_false_is_a_validation_error(self):
        res = self.put(self.anu, {"device_user_id": "7", "consent": False})
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        self.anu.refresh_from_db()
        self.assertEqual(self.anu.biometric_ref, "")
        self.assertIsNone(self.consent())

    def test_clearing_the_id_keeps_consent(self):
        self.put(self.anu, {"device_user_id": "7", "consent": True})
        res = self.put(self.anu, {"device_user_id": ""})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["staff"]["device_user_id"], "")
        self.assertIsNotNone(res.data["data"]["staff"]["consent_at"])
        self.assertIsNone(self.consent().withdrawn_at)

    def test_clear_with_consent_false_withdraws_and_giving_again_reuses_the_row(self):
        self.put(self.anu, {"device_user_id": "7", "consent": True})
        first = self.consent()
        res = self.put(self.anu, {"device_user_id": "", "consent": False})
        self.assertEqual(res.status_code, 200)
        staff = res.data["data"]["staff"]
        self.assertEqual((staff["device_user_id"], staff["consent_at"]), ("", None))
        withdrawn = self.consent()
        self.assertIsNotNone(withdrawn.withdrawn_at)
        listed = self.client.get("/api/v1/biometric/staff/", **self.h).data["data"]
        self.assertEqual({r["username"]: r["consent_at"] for r in listed}, {"anu": None, "owner": None})
        self.assertEqual([a.payload["consent"] for a in self.audits("biometric.staff_consent")], ["given", "withdrawn"])

        # Nothing left to withdraw: no second "withdrawn" row.
        self.put(self.anu, {"device_user_id": "", "consent": False})
        self.assertEqual(len(self.audits("biometric.staff_consent")), 2)

        # An ID again now needs consent again…
        self.assertEqual(self.put(self.anu, {"device_user_id": "7"}).data["error"]["code"], "consent_required")
        # …and giving it reuses the same row.
        again = self.put(self.anu, {"device_user_id": "7", "consent": True})
        self.assertEqual(again.status_code, 200)
        row = self.consent()
        self.assertEqual(row.pk, first.pk)
        self.assertIsNone(row.withdrawn_at)
        self.assertGreater(row.given_at, first.given_at)
        self.assertEqual(StaffBiometricConsent.objects.filter(user=self.anu).count(), 1)
        self.assertEqual(
            [a.payload["consent"] for a in self.audits("biometric.staff_consent")], ["given", "withdrawn", "given"]
        )

    def test_consent_true_with_empty_id_records_consent_only(self):
        res = self.put(self.anu, {"device_user_id": "", "consent": True})
        self.assertEqual(res.status_code, 200)
        self.assertIsNotNone(res.data["data"]["staff"]["consent_at"])
        self.assertEqual(res.data["data"]["staff"]["device_user_id"], "")
        # The ID can follow later without sending consent again.
        self.assertEqual(self.put(self.anu, {"device_user_id": "9"}).status_code, 200)

    def test_form_data_without_consent_is_not_read_as_false(self):
        self.put(self.anu, {"device_user_id": "7", "consent": True})
        res = self.put(self.anu, {"device_user_id": "8"}, format="multipart")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIsNone(self.consent().withdrawn_at)

    # --- safety -----------------------------------------------------------------------------

    def test_taken_id_records_no_consent(self):
        set_device_user_id(tenant=self.tenant, user=self.owner, device_user_id="7")
        res = self.put(self.anu, {"device_user_id": "7", "consent": True})
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "device_id_taken"))
        self.assertIsNone(self.consent())
        self.assertEqual(self.audits("biometric.staff_consent"), [])

    def test_other_shop_staff_and_consents_are_invisible(self):
        other = make_shop("othercafe")
        stranger = User.objects.create_user(tenant=other, login_name="raju", password="pass12345")
        res = self.put(stranger, {"device_user_id": "7", "consent": True})
        self.assertEqual(res.status_code, 404)
        self.assertFalse(StaffBiometricConsent.objects.exists())

        rival_owner = User.objects.get(tenant=other, login_name="owner")
        rival = APIClient()
        rival.force_authenticate(rival_owner)
        ok = rival.put(
            f"/api/v1/biometric/staff/{stranger.id}/", {"device_user_id": "7", "consent": True},
            format="json", HTTP_X_TENANT_SLUG="othercafe",
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(StaffBiometricConsent.objects.get().tenant_id, other.id)
        mine = self.client.get("/api/v1/biometric/staff/", **self.h).data["data"]
        self.assertEqual({r["username"] for r in mine}, {"owner", "anu"})
        self.assertTrue(all(r["consent_at"] is None for r in mine))
        # Shop A's token can't reach shop B's staff list.
        self.assertEqual(self.client.get("/api/v1/biometric/staff/", HTTP_X_TENANT_SLUG="othercafe").status_code, 403)

    def test_legacy_linked_staff_without_consent_still_punch(self):
        """Linked before 2026-10-27 (no consent row): punches keep working; "Record consent"
        is a PUT with the same ID and consent: true."""
        device = claim_device(tenant=self.tenant, serial=SN)
        device.apply_from = local(2026, 10, 1, 0, 0)
        device.save(update_fields=["apply_from"])
        set_device_user_id(tenant=self.tenant, user=self.anu, device_user_id="7")  # the old path
        res = self.client.generic(
            "POST",
            f"/iclock/cdata?SN={SN}&table=ATTLOG&Stamp=1",
            b"7\t2026-10-14 09:00:00\t0\t1\t0\n7\t2026-10-14 18:00:00\t0\t1\t0\n",
            content_type="text/plain",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(list(AttendanceEvent.objects.values_list("status", flat=True)), ["applied", "applied"])
        shift = StaffShift.objects.get(user=self.anu)
        self.assertEqual((shift.clocked_in_at, shift.clocked_out_at), (local(2026, 10, 14, 9, 0), local(2026, 10, 14, 18, 0)))

        listed = {r["username"]: r for r in self.client.get("/api/v1/biometric/staff/", **self.h).data["data"]}
        self.assertEqual((listed["anu"]["device_user_id"], listed["anu"]["consent_at"]), ("7", None))
        self.assertEqual(self.put(self.anu, {"device_user_id": "7"}).data["error"]["code"], "consent_required")
        recorded = self.put(self.anu, {"device_user_id": "7", "consent": True})
        self.assertEqual(recorded.status_code, 200)
        self.assertIsNotNone(recorded.data["data"]["staff"]["consent_at"])
        self.assertEqual(recorded.data["data"]["replayed"], 0)
        self.assertEqual(len(self.audits("biometric.staff_consent")), 1)
        self.assertEqual(self.audits("biometric.staff_device_id"), [])  # ID unchanged → no row

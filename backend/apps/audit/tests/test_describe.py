"""Plain audit rows: the registry, sentences and Needs a look (audit.md § Plain rows, § Kinds,
§ Needs a look)."""
from __future__ import annotations

import ast
import json
import re
from decimal import Decimal
from pathlib import Path

from django.test import SimpleTestCase

from apps.audit import describe as d
from apps.audit.describe import describe_rows
from apps.audit.models import AuditLog
from apps.audit.selectors import needs_look
from apps.audit.tests.base import MAZAK_LINE, ActivityBase
from apps.catalog.models import Category
from apps.catalog.services import add_variant, create_menu_item

APPS = Path(__file__).resolve().parents[2]
ACTION_RE = re.compile(r"^[a-z_]+(\.[a-z_]+)+$")


def _func_name(node: ast.Call) -> str:
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def written_actions() -> tuple[set[str], set[str]]:
    """Every audit action the backend writes: (actions, f-string prefixes). Reads each call
    of a function with "audit" in its name: the ``action=`` keyword, or a positional string
    that looks like an action (``_audit(request, "ops.biometric.…")``). Names resolve to the
    module's constants; ``a if x else b`` gives both."""
    actions: set[str] = set()
    prefixes: set[str] = set()
    for path in APPS.rglob("*.py"):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        consts = {
            t.id: n.value.value
            for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, str)
            for t in n.targets if isinstance(t, ast.Name)
        }

        def take(value) -> None:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                actions.add(value.value)
            elif isinstance(value, ast.Name) and value.id in consts:
                actions.add(consts[value.id])
            elif isinstance(value, ast.IfExp):
                take(value.body)
                take(value.orelse)
            elif isinstance(value, ast.JoinedStr):
                head = value.values[0] if value.values else None
                if isinstance(head, ast.Constant):
                    prefixes.add(head.value)

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or "audit" not in _func_name(node).lower():
                continue
            kw = [k for k in node.keywords if k.arg == "action"]
            if kw:
                take(kw[0].value)
                continue
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and ACTION_RE.match(arg.value):
                    actions.add(arg.value)
    return actions, prefixes


class RegistryTests(SimpleTestCase):
    def test_every_written_action_is_in_the_registry(self):
        actions, prefixes = written_actions()
        # The scan really ran (≈ 100 actions today); a broken scan must not pass quietly.
        self.assertGreater(len(actions), 80, sorted(actions))
        for must in ("invoice.remove_items", "invoice.receipt_original", "inventory.low_stock.digest",
                     "staff.deactivate", "ops.biometric.profile_create", "print.section.delete",
                     "order.create", "order.kot", "auth.login", "auth.logout", "tenant.reset"):
            self.assertIn(must, actions)
        missing = sorted(a for a in actions if a not in d.REGISTRY)
        self.assertEqual(missing, [], "add these to apps/audit/describe.py REGISTRY")
        # f"cashdesk.{mv.kind}": every movement kind is registered.
        self.assertIn("cashdesk.", prefixes)
        for prefix in prefixes:
            self.assertTrue(any(a.startswith(prefix) for a in d.REGISTRY), prefix)
        from apps.cashdesk.models import CashMovement

        for kind in CashMovement.Kind.values:
            self.assertIn(f"cashdesk.{kind}", d.REGISTRY)

    def test_kinds_are_known_and_families_agree(self):
        for action, spec in d.REGISTRY.items():
            self.assertIn(spec.kind, d.KINDS, action)
            self.assertTrue(spec.label, action)
            for prefix, kind in d.FAMILY_KINDS:
                if action.startswith(prefix):
                    self.assertEqual(spec.kind, kind, f"{action} vs family {prefix}")
                    break
        for action in d.VOID_ACTIONS:
            self.assertEqual(d.kind_of(action), d.MONEY_LOST)

    def test_unknown_action_falls_back(self):
        self.assertEqual(d.kind_of("foo.bar_baz"), d.OTHER)
        self.assertEqual(d.kind_of("cashdesk.new_thing"), d.CASH_DAY)
        self.assertEqual(d.words("foo.bar_baz"), "Foo bar baz")

    def test_quantities_and_money_tokens(self):
        self.assertEqual(d.qty("1.000"), "1")
        self.assertEqual(d.qty("0.500"), "0.5")
        self.assertEqual(d.qty("10.000"), "10")
        self.assertEqual(d.m("1200"), "{m:1200.00}")
        self.assertEqual(d.change_phrase("price", "1200.00", "1280.00"), "price {m:1200.00} → {m:1280.00}")
        self.assertEqual(d.change_phrase("manager_pin_required", True, False), "manager PIN on → off")
        self.assertEqual(d.change_phrase("category_id", "a", "b"), "category changed")

    def test_counts_leave_orders_out_of_all(self):
        counts = d.kind_counts([("order.kot", 5), ("invoice.payment", 2), ("foo.bar", 1)])
        self.assertEqual(counts["orders"], 5)
        self.assertEqual(counts["money_in"], 2)
        self.assertEqual(counts["all"], 3)  # other counts in all only
        self.assertEqual(set(counts), {"all", *d.TAB_KINDS})


class DescribeTests(ActivityBase):
    def one(self, row: AuditLog) -> dict:
        (plain,), _ = describe_rows([AuditLog.objects.select_related("actor").get(pk=row.pk)])
        return plain

    def test_mazak_removal_reads_as_a_sentence(self):
        plain = self.one(self.mazak_removal())
        self.assertEqual(plain["kind"], "money_lost")
        self.assertEqual(plain["label"], "Item removed")
        self.assertEqual(plain["who"], "Shabeer")
        self.assertEqual(plain["text"], "removed 1× Peri peri alfaham mandhi (Quarter) from Table 4's bill")
        self.assertEqual(plain["note"], "Wrong item · OK'd by Siju")
        self.assertEqual(plain["money"], {"delta": "-240.00", "before": "500.00", "after": "260.00"})
        self.assertEqual(plain["details"], [
            {"label": "Bill total", "value": "{m:500.00} → {m:260.00}"},
            {"label": "Reason", "value": "Wrong item"},
            {"label": "Kitchen", "value": "Not sent to the kitchen yet"},
            {"label": "OK'd by", "value": "Siju (manager)"},
            {"label": "Bill", "value": "Table 4 · open bill"},
        ])
        self.assertEqual(plain["needs_look"], "")

    def test_removal_money_is_what_the_bill_lost_tax_included(self):
        # removed_value is the items' own value; the bill also lost their tax (252 → 147).
        plain = self.one(self.mazak_removal(total_before="252.00", total_after="147.00",
                                            removed_value="100.00"))
        self.assertEqual(plain["money"], {"delta": "-105.00", "before": "252.00", "after": "147.00"})
        plain = self.one(self.mazak_removal(total_before=None, total_after=None))
        self.assertEqual(plain["money"]["delta"], "-240.00")

    def test_fired_removal_needs_a_look_and_self_approval_has_no_okd(self):
        row = self.mazak_removal(
            lines=[{**MAZAK_LINE, "was_status": "preparing"}],
            approved_by=str(self.shabeer.id),
        )
        plain = self.one(row)
        self.assertEqual(plain["needs_look"], "Removed after KOT")
        self.assertEqual(plain["note"], "Wrong item")
        self.assertIn({"label": "Kitchen", "value": "Already sent to the kitchen"}, plain["details"])

    def test_closed_bill_shows_its_number(self):
        inv = self.close_bill("M-0398")
        row = self.row("invoice.payment", actor=self.shabeer, object_type="Payment",
                       object_id="00000000-0000-4000-8000-0000000000aa",
                       payload={"invoice_id": str(inv.id), "number": "OPEN-1", "method": "upi",
                                "amount": "1640.00", "tip_amount": "0", "reference": ""})
        plain = self.one(row)
        self.assertEqual((plain["kind"], plain["label"]), ("money_in", "Bill paid"))
        self.assertEqual(plain["text"], "took {m:1640.00} by UPI for bill M-0398")
        self.assertEqual(plain["money"], {"delta": "1640.00", "before": None, "after": None})
        self.assertIn({"label": "Bill", "value": "Bill M-0398"}, plain["details"])

    def test_one_row_per_kind(self):
        cat = Category.objects.for_tenant(self.shop).first()
        item = create_menu_item(tenant=self.shop, category=cat, name="Chicken madhooth",
                                base_price=Decimal("1000"))
        variant = add_variant(tenant=self.shop, item=item, name="Full", price=Decimal("1280.00"))
        rows = {
            "cash_day": self.row("cash_drawer.open", actor=self.shabeer, payload={"reason": "Change"}),
            "menu": self.row("catalog.variant.update", actor=self.siju, object_type="MenuItemVariant",
                             object_id=variant.id,
                             payload={"item_id": str(item.id), "changed": ["price"],
                                      "before": {"price": "1200.00"}, "after": {"price": "1280.00"}}),
            "staff": self.row("staff.create", actor=self.owner, object_type="User", object_id=self.shabeer.id,
                              payload={"login_name": "anu", "role": "cashier"}),
            "settings": self.row("tenant.settings.update", actor=self.owner,
                                 payload={"changed": ["bill_look"], "before": {"bill_look": "classic"},
                                          "after": {"bill_look": "khamang"}}),
            "sign_in": self.row("auth.login", actor=self.shabeer,
                                payload={"device": "Counter PC (Windows, Chrome)", "new_device": False}),
            "orders": self.row("order.kot", actor=self.shabeer, object_type="Order", object_id=self.order.id,
                               payload={"order_id": str(self.order.id), "number": self.order.number,
                                        "table": "4", "add_on": False,
                                        "lines": [{"name": "Tea", "quantity": "2.000"},
                                                  {"name": "Vada", "quantity": "1.000"}]}),
            "money_lost": self.row("invoice.refund", actor=self.owner, object_type="CreditNote",
                                   object_id="00000000-0000-4000-8000-0000000000bb",
                                   payload={"credit_note": "CN-1", "invoice_id": str(self.close_bill("B-2201").id),
                                            "invoice_number": "B-2201", "mode": "full", "total": "150.00",
                                            "refund_method": "cash", "reason_code": "quality",
                                            "reason_note": "Cold food", "restock": False}),
            "other": self.row("foo.bar_baz"),
        }
        want = {
            "cash_day": ("Drawer opened", "opened the cash drawer without a sale"),
            "menu": ("Price changed", "changed the price of Chicken madhooth (Full) from {m:1200.00} to {m:1280.00}"),
            "staff": ("Staff added", "added Anu as cashier"),
            "settings": ("Settings", "changed bill look: Classic → Khamang"),
            "sign_in": ("Signed in", "signed in on Counter PC (Windows, Chrome)"),
            "orders": ("KOT sent", "sent 2× Tea and 1× Vada to the kitchen for Table 4"),
            "money_lost": ("Refund", "refunded {m:150.00} on bill B-2201 in cash"),
            "other": ("Foo bar baz", "Foo bar baz"),
        }
        got_rows = list(AuditLog.objects.select_related("actor").filter(pk__in=[r.pk for r in rows.values()]))
        plain, _ = describe_rows(got_rows)
        by_id = {str(r.pk): p for r, p in zip(got_rows, plain)}
        for kind, row in rows.items():
            got = by_id[str(row.pk)]
            self.assertEqual(got["kind"], kind)
            self.assertEqual((got["label"], got["text"]), want[kind], kind)
            blob = json.dumps(got, ensure_ascii=False)
            for symbol in ("₹", "Rs", "INR", "$"):
                self.assertNotIn(symbol, blob, kind)
        self.assertEqual(by_id[str(rows["cash_day"].pk)]["needs_look"], "Drawer opened, no sale")
        self.assertEqual(by_id[str(rows["money_lost"].pk)]["needs_look"], "Refund")
        self.assertEqual(by_id[str(rows["money_lost"].pk)]["money"]["delta"], "-150.00")
        self.assertIn("Quality complaint", by_id[str(rows["money_lost"].pk)]["note"] + json.dumps(
            by_id[str(rows["money_lost"].pk)]["details"]))
        self.assertIn({"label": "Price", "value": "{m:1200.00} → {m:1280.00}"},
                      by_id[str(rows["menu"].pk)]["details"])

    def test_meelmate_staff_and_no_actor(self):
        mm = self.one(self.row("tenant.settings.update", actor=self.ops,
                               payload={"changed": ["manager_pin_required"],
                                        "before": {"manager_pin_required": True},
                                        "after": {"manager_pin_required": False}}))
        self.assertEqual(mm["who"], "MeelMate")
        self.assertEqual(mm["text"], "turned off manager PIN")
        task = self.one(self.row("tenant.trial_expired", payload={"from": "trial", "to": "expired"}))
        self.assertEqual(task["who"], "")
        self.assertTrue(task["text"][0].isupper())

    def test_other_shops_bill_never_leaks(self):
        other = self.make_shop("actother", "Other", preset="everything")
        from apps.billing.models import Invoice
        from apps.billing.services import create_invoice

        theirs = create_invoice(tenant=other)
        Invoice.objects.filter(pk=theirs.pk).update(status="closed", number="SECRET-1")
        row = self.row("invoice.close", actor=self.shabeer, object_type="Invoice", object_id=theirs.id,
                       payload={"number": "OPEN-9", "total": "10.00", "tax_amount": "0", "discount_amount": "0"})
        plain = self.one(row)
        self.assertNotIn("SECRET-1", json.dumps(plain))

    def test_every_builder_handles_an_empty_payload(self):
        rows = [self.row(action, actor=self.shabeer) for action in d.REGISTRY]
        rows = list(AuditLog.objects.select_related("actor").filter(pk__in=[r.pk for r in rows]))
        with self.assertNoLogs("apps.audit.describe", level="WARNING"):
            plain, _ = describe_rows(rows)
        for row, got in zip(rows, plain):
            self.assertEqual(got["kind"], d.REGISTRY[row.action].kind, row.action)
            self.assertTrue(got["text"], row.action)
            self.assertNotIn("None", got["text"], row.action)

    def test_odd_payload_never_breaks(self):
        plain = self.one(self.row("invoice.remove_items", actor=self.shabeer, payload={"lines": "oops",
                                                                                         "removed_value": []}))
        self.assertEqual(plain["kind"], "money_lost")
        self.assertTrue(plain["text"])


class NeedsLookTests(ActivityBase):
    def reasons(self) -> dict[str, str]:
        rows = list(AuditLog.objects.filter(tenant=self.shop).select_related("actor").order_by("created_at"))
        plain, _ = describe_rows(rows)
        return {str(r.pk): p["needs_look"] for r, p in zip(rows, plain)}

    def test_each_rule_and_the_sql_prefilter_agree(self):
        flagged = {
            self.row("cash_drawer.open", actor=self.shabeer, payload={"reason": ""}): "Drawer opened, no sale",
            self.row("invoice.refund", actor=self.owner, payload={"total": "10.00"}): "Refund",
            self.row("order.line.void", actor=self.shabeer,
                     payload={"name": "Tea", "quantity": "1.000", "was_status": "preparing"}): "Removed after KOT",
            self.row("order.line.quantity_decrease", actor=self.shabeer,
                     payload={"name": "Tea", "before_quantity": "3", "after_quantity": "2"}): "Removed after KOT",
            self.row("order.cancel", actor=self.siju,
                     payload={"number": "ORD-1", "approved_by": str(self.siju.id), "lines": []}): "Removed after KOT",
            self.mazak_removal(lines=[{**{"name": "A", "quantity_before": "1", "quantity_removed": "1"},
                                       "was_status": "pending"},
                                      {"name": "B", "quantity_before": "1", "quantity_removed": "1",
                                       "was_status": "ready"}]): "Removed after KOT",
            self.row("auth.login", actor=self.shabeer,
                     payload={"device": "Phone", "new_device": True}): "New device",
        }
        quiet = [
            self.row("order.line.void", actor=self.shabeer,
                     payload={"name": "Tea", "quantity": "1", "was_status": "pending"}),
            self.row("order.cancel", actor=self.shabeer, payload={"number": "ORD-2", "approved_by": "", "lines": []}),
            self.mazak_removal(),
            self.row("auth.login", actor=self.shabeer, payload={"device": "Phone", "new_device": False}),
            self.row("invoice.payment", actor=self.shabeer, payload={"amount": "1"}),
        ]
        reasons = self.reasons()
        for row, reason in flagged.items():
            self.assertEqual(reasons[str(row.pk)], reason, row.action)
        for row in quiet:
            self.assertEqual(reasons[str(row.pk)], "", row.action)
        count, top = needs_look(AuditLog.objects.filter(tenant=self.shop))
        self.assertEqual(count, len(flagged))
        self.assertEqual(len(top), len(flagged))
        self.assertEqual(top, sorted(top, key=lambda r: r.created_at, reverse=True))
        count, top = needs_look(AuditLog.objects.filter(tenant=self.shop), limit=3)
        self.assertEqual((count, len(top)), (len(flagged), 3))

    def test_price_change_in_service_only_near_a_closed_bill(self):
        def price_row(at, field="base_price", changed=None):
            return self.row("catalog.item.update", actor=self.siju, object_type="MenuItem",
                            object_id="00000000-0000-4000-8000-0000000000cc", at=at,
                            payload={"name": "Tea", "changed": changed or [field],
                                     "before": {field: "10.00"}, "after": {field: "12.00"}})

        self.close_bill("M-1", at=self.hours(10))
        busy = price_row(self.hours(11))           # bill closed 1 h later → in service
        busy_variant = self.row("catalog.variant.update", actor=self.siju, at=self.hours(9),
                                payload={"changed": ["price"], "before": {"price": "1"}, "after": {"price": "2"}})
        quiet_far = price_row(self.hours(13))      # 3 h before the bill
        quiet_name = price_row(self.hours(10), field="name")  # not a price
        reasons = self.reasons()
        self.assertEqual(reasons[str(busy.pk)], "Price changed in service")
        self.assertEqual(reasons[str(busy_variant.pk)], "Price changed in service")
        self.assertEqual(reasons[str(quiet_far.pk)], "")
        self.assertEqual(reasons[str(quiet_name.pk)], "")
        count, _ = needs_look(AuditLog.objects.filter(tenant=self.shop))
        self.assertEqual(count, 2)

    def test_a_closed_bill_in_another_shop_does_not_count(self):
        other = self.make_shop("actpriceo", "Other", preset="everything")
        from apps.billing.models import Invoice
        from apps.billing.services import create_invoice

        theirs = create_invoice(tenant=other)
        Invoice.objects.filter(pk=theirs.pk).update(status="closed", number="X-1", closed_at=self.hours(1))
        row = self.row("catalog.item.update", actor=self.siju, at=self.hours(1),
                       payload={"name": "Tea", "changed": ["base_price"], "before": {"base_price": "1"},
                                "after": {"base_price": "2"}})
        self.assertEqual(self.reasons()[str(row.pk)], "")

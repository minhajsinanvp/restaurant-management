"""Print job queue for cafe agent — see docs/v2/types/print-jobs.md."""
from __future__ import annotations

import uuid

from django.db import models
from django.db.models import Value
from django.utils import timezone

from apps.core.models import TenantAwareModel


class PrintStation(TenantAwareModel):
    """A printer role in a branch: Kitchen / Bar / Desserts / Counter (receipt).

    KOT lines route by ``Category.print_station`` / ``MenuItem.print_station`` (a station
    *code*, resolved per branch); bills, credit notes, Z reports and drawer kicks go to the
    branch's receipt station. See docs/v2/types/print-jobs.md § Routing.
    """

    branch = models.ForeignKey(
        "core.Branch", on_delete=models.CASCADE, related_name="print_stations"
    )
    code = models.SlugField(max_length=32)
    name = models.CharField(max_length=64)
    is_default_kitchen = models.BooleanField(default=False)
    is_receipt = models.BooleanField(default=False)
    # Supplier (pass) printer: a copy of every KOT of the branch on one slip. One station per
    # supplier printer, several per branch (print-jobs.md § Supplier printer).
    is_supplier = models.BooleanField(default=False)
    # Which orders a supplier station takes: every table, else its picked tables (+ orders
    # with no table when ``supplier_takeaway``). Unused on other stations.
    supplier_all_tables = models.BooleanField(default=True)
    supplier_tables = models.ManyToManyField(
        "tables.Table", blank=True, related_name="supplier_stations"
    )
    supplier_takeaway = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch", "code"],
                name="printjobs_station_branch_code_uniq",
            ),
            models.UniqueConstraint(
                fields=["branch"],
                condition=models.Q(is_default_kitchen=True),
                name="printjobs_station_one_default_kitchen",
            ),
            models.UniqueConstraint(
                fields=["branch"],
                condition=models.Q(is_receipt=True),
                name="printjobs_station_one_receipt",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.branch_id}:{self.code}"


class BranchPrintSettings(TenantAwareModel):
    """Per-branch printer prefs (cash drawer). Missing row = defaults."""

    branch = models.ForeignKey(
        "core.Branch", on_delete=models.CASCADE, related_name="print_settings"
    )
    cash_drawer_enabled = models.BooleanField(default=False)
    # ESC p m: 0 = drawer kick-out connector pin 2, 1 = pin 5
    drawer_pin = models.PositiveSmallIntegerField(default=0)
    # Routing comes from the superadmin printer map (print-jobs.md § Printer map): set by the
    # first map save, never cleared by the UI. Jobs with no printer to go to are not created.
    routing_managed = models.BooleanField(default=False)
    # Supplier printer slips (print-jobs.md § Supplier printer → Shop choices): one choice per
    # shop, saved on every branch by the printer map.
    SUPPLIER_ADDON_CHOICES = (("new_items", "New items only"), ("full_order", "Full order again"))
    SUPPLIER_CANCEL_CHOICES = (
        ("small", "Small cancel slip"),
        ("full_order", "Full order, item crossed"),
        ("none", "No slip"),
    )
    supplier_addon = models.CharField(max_length=16, choices=SUPPLIER_ADDON_CHOICES, default="new_items")
    supplier_cancel = models.CharField(max_length=16, choices=SUPPLIER_CANCEL_CHOICES, default="small")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch"], name="printjobs_branch_settings_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.branch_id}:drawer={self.cash_drawer_enabled}"


class PrintJob(TenantAwareModel):
    class Kind(models.TextChoices):
        BILL = "bill", "Bill"
        KOT = "kot", "KOT"
        CREDIT_NOTE = "credit_note", "Credit note"
        Z_REPORT = "z_report", "Z report"
        DRAWER_KICK = "drawer_kick", "Drawer kick"
        # Table move slip (table-moves.md). Agents >= 0.5.0 only: never in LEGACY_AGENT_KINDS,
        # only claimed by an agent that lists it in ``kinds=`` (older agents would print an
        # unknown KOT type as a NEW KOT and the kitchen would cook it again).
        KOT_MOVE = "kot_move", "KOT table move"
        # Expense / salary voucher slip (expenses.md § Voucher slip). Agents >= 1.2.8 only:
        # never in LEGACY_AGENT_KINDS, claimed only by an agent that lists it in ``kinds=``,
        # and not even queued unless a bill printer's app reports >= 1.2.8.
        EXPENSE_VOUCHER = "expense_voucher", "Expense voucher"
        # Sales statement on the bill printer (reporting.md § Print on bill printer). Agents
        # >= 1.3.0 only, same rules as the expense voucher.
        SALES_STATEMENT = "sales_statement", "Sales statement"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PRINTING = "printing", "Printing"
        PRINTED = "printed", "Printed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    payload = models.JSONField(default=dict)
    invoice = models.ForeignKey(
        "billing.Invoice",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="print_jobs",
    )
    order = models.ForeignKey(
        "orders.Order",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="print_jobs",
    )
    client_uuid = models.UUIDField(null=True, blank=True)
    device_label = models.CharField(max_length=128, blank=True, default="")
    error_message = models.CharField(max_length=512, blank=True, default="")
    printed_at = models.DateTimeField(null=True, blank=True)
    # Eligibility clock for agent poll / auto-timeout (reset on manual retry).
    queued_at = models.DateTimeField(default=timezone.now, db_index=True)
    # Routing target (null = unrouted → catch-all agents). See print-jobs.md § Routing.
    station = models.ForeignKey(
        PrintStation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="jobs",
    )
    # Set when an agent poll claims the job (pending → printing).
    claimed_at = models.DateTimeField(null=True, blank=True)
    claimed_by = models.CharField(max_length=64, blank=True, default="")
    # Paper the slip used, from the ``printed`` ack (print-jobs.md § Paper low, § Paper use).
    paper_used_mm = models.PositiveIntegerField(null=True, blank=True)
    # Backup printer copy (print-jobs.md § 4. Backup printer): the failed job it copies. A copy
    # never makes another copy. ``for_agent`` routes a job to exactly one print app (its
    # ``agent_id``); "" = normal station routing.
    backup_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="backup_copies"
    )
    for_agent = models.CharField(max_length=64, blank=True, default="", db_default="")

    class Meta:
        ordering = ["queued_at"]
        indexes = [
            models.Index(fields=["tenant", "status", "queued_at"]),
            models.Index(fields=["tenant", "status", "created_at"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "client_uuid"],
                name="printjobs_tenant_client_uuid_uniq",
                condition=models.Q(client_uuid__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind}:{self.status}:{self.id}"


class PrintAgent(TenantAwareModel):
    """Cafe-side print agent presence — heartbeat so Admin knows who is live."""

    PAPER_CHOICES = ((58, "58 mm"), (80, "80 mm"))
    PAPER_SIZES = (58, 80)

    agent_id = models.SlugField(max_length=64)  # stable per cafe PC, e.g. counter-1
    device_label = models.CharField(max_length=128, blank=True, default="")
    transport = models.CharField(max_length=32, blank=True, default="")
    os_name = models.CharField(max_length=32, blank=True, default="")
    agent_version = models.CharField(max_length=32, blank=True, default="")
    printer_status = models.CharField(max_length=32, blank=True, default="online")
    meta = models.JSONField(default=dict, blank=True)
    last_seen = models.DateTimeField(null=True, blank=True)
    # Station routing (agent >= 0.4.0). Admin assignment wins over what the agent declares.
    stations = models.ManyToManyField(PrintStation, blank=True, related_name="agents")
    declared_stations = models.JSONField(default=list, blank=True)
    branch_code = models.CharField(max_length=64, blank=True, default="")
    # Last poll that sent agent_id — "live station agent" for catch-all routing.
    last_poll_at = models.DateTimeField(null=True, blank=True)
    # Superadmin ticked nothing for this printer (print-jobs.md § Printer map): it claims no
    # job, whatever it declares. New print apps in a managed shop start here.
    prints_nothing = models.BooleanField(default=False)
    # Paper set by superadmin (print-jobs.md § Paper width): 58 | 80; null = the print app's
    # own ``paper:`` config. Sent back on every heartbeat; agents >= 0.8.0 use it.
    paper_mm = models.PositiveSmallIntegerField(null=True, blank=True, choices=PAPER_CHOICES)
    # Superadmin asked for the print app's log (print-jobs.md § Print app log). The heartbeat
    # answers ``send_log: true`` while set; the next ``reason=requested`` upload clears it.
    log_requested_at = models.DateTimeField(null=True, blank=True)
    # Paper low (print-jobs.md § Paper low + printer check, agent 1.2.6).
    paper_low_enabled = models.BooleanField(default=True, db_default=True)
    roll_length_m = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    paper_low_bills = models.PositiveSmallIntegerField(default=5, db_default=5)
    roll_started_at = models.DateTimeField(null=True, blank=True)
    roll_used_mm = models.PositiveIntegerField(default=0, db_default=0)
    avg_bill_mm = models.PositiveIntegerField(null=True, blank=True)
    # The last 20 BILL slip lengths behind ``avg_bill_mm``.
    bill_mm_samples = models.JSONField(default=list, blank=True, db_default=Value([], output_field=models.JSONField()))
    # 1.2.7 per-printer switches (print-jobs.md § Printer setup checklist + 1.2.7 extras).
    backup_route_enabled = models.BooleanField(default=False, db_default=False)
    backup_route = models.JSONField(null=True, blank=True)  # {transport: network, host, port}
    backup_printer = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="backup_for"
    )
    self_check_enabled = models.BooleanField(default=True, db_default=True)
    kot_buzzer = models.BooleanField(default=False, db_default=False)
    reprint_last_enabled = models.BooleanField(default=True, db_default=True)

    class Meta:
        ordering = ["-last_seen", "agent_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "agent_id"],
                name="printjobs_tenant_agent_id_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(paper_mm__isnull=True) | models.Q(paper_mm__in=[58, 80]),
                name="printjobs_agent_paper_mm_58_80",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "last_seen"]),
        ]

    def __str__(self) -> str:
        return f"{self.agent_id}:{self.last_seen}"


class PrintAgentLog(TenantAwareModel):
    """The print app's own log file, uploaded on request or after a freeze / crash
    (print-jobs.md § Print app log). Newest 10 per agent, nothing older than 30 days."""

    class Reason(models.TextChoices):
        REQUESTED = "requested", "Requested by support"
        RESTARTED_AFTER_FREEZE = "restarted_after_freeze", "Restarted after a freeze"
        CRASH = "crash", "Crash"

    agent = models.ForeignKey(PrintAgent, on_delete=models.CASCADE, related_name="logs")
    reason = models.CharField(max_length=32, choices=Reason.choices, default=Reason.REQUESTED)
    text = models.TextField(blank=True, default="")
    agent_version = models.CharField(max_length=32, blank=True, default="")
    computer = models.CharField(max_length=128, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["tenant", "agent", "created_at"]),
            models.Index(fields=["tenant", "reason", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.agent_id}:{self.reason}:{self.created_at}"

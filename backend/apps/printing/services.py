"""KOT payload + station routing helpers."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from apps.billing.models import RestaurantSettings
from apps.catalog.models import MenuItem
from apps.orders.models import Order, OrderItem
from apps.printing.models import (
    KitchenStation,
    PrintJob,
    PrintJobKind,
    PrintJobStatus,
    Printer,
    PrinterPurpose,
)


def printer_is_online(printer: Printer, heartbeat_seconds: int) -> bool:
    if not printer.last_seen_at:
        return False
    return printer.last_seen_at >= timezone.now() - timedelta(
        seconds=max(5, heartbeat_seconds)
    )


def _printer_usable(printer: Printer | None, settings: RestaurantSettings) -> bool:
    if printer is None or not printer.is_active:
        return False
    if not (printer.host or "").strip():
        return False
    if not settings.print_fallback_enabled:
        return True
    # Never seen yet → still usable (first deploy / no agent heartbeat yet)
    if not printer.last_seen_at:
        return True
    hb = settings.printer_heartbeat_seconds or 30
    return printer_is_online(printer, hb)


def _first_usable(candidates, settings: RestaurantSettings) -> Printer | None:
    seen: set = set()
    for p in candidates:
        if p is None:
            continue
        pid = str(p.id)
        if pid in seen:
            continue
        seen.add(pid)
        if _printer_usable(p, settings):
            return p
    return None


def _active_printers(tenant_id):
    return list(
        Printer.objects.filter(tenant_id=tenant_id, is_active=True)
        .exclude(host__isnull=True)
        .exclude(host="")
        .order_by("created_at")
    )


def resolve_kot_printer(
    settings: RestaurantSettings,
    preferred: Printer | None = None,
) -> Printer | None:
    """
    Staff order KOT target:
    preferred (station) → settings.kot_printer → purpose KITCHEN/ANY →
    optional bill/cashier fallback → any active.
    """
    tenant_id = settings.tenant_id
    candidates: list[Printer | None] = [preferred]
    if settings.kot_printer_id:
        candidates.append(settings.kot_printer)

    for purpose in (PrinterPurpose.KITCHEN, PrinterPurpose.ANY):
        candidates.append(
            Printer.objects.filter(
                tenant_id=tenant_id, purpose=purpose, is_active=True
            )
            .order_by("created_at")
            .first()
        )

    picked = _first_usable(candidates, settings)
    if picked:
        return picked

    if not settings.print_fallback_enabled:
        # Return preferred/configured even if offline so job still queues
        for p in candidates:
            if p and p.is_active:
                return p
        return None

    if settings.print_fallback_to_cashier:
        if settings.bill_printer_id and _printer_usable(settings.bill_printer, settings):
            return settings.bill_printer
        cashier = (
            Printer.objects.filter(
                tenant_id=tenant_id, purpose=PrinterPurpose.CASHIER, is_active=True
            )
            .order_by("created_at")
            .first()
        )
        if _printer_usable(cashier, settings):
            return cashier

    for p in _active_printers(tenant_id):
        if _printer_usable(p, settings):
            return p
    # Last resort: any active with host
    return _active_printers(tenant_id)[0] if _active_printers(tenant_id) else None


def resolve_bill_printer(settings: RestaurantSettings) -> Printer | None:
    """
    Cashier bill target:
    settings.bill_printer → purpose CASHIER → optional any active fallback.
    """
    tenant_id = settings.tenant_id
    candidates: list[Printer | None] = []
    if settings.bill_printer_id:
        candidates.append(settings.bill_printer)
    candidates.append(
        Printer.objects.filter(
            tenant_id=tenant_id, purpose=PrinterPurpose.CASHIER, is_active=True
        )
        .order_by("created_at")
        .first()
    )
    candidates.append(
        Printer.objects.filter(
            tenant_id=tenant_id, purpose=PrinterPurpose.ANY, is_active=True
        )
        .order_by("created_at")
        .first()
    )

    picked = _first_usable(candidates, settings)
    if picked:
        return picked

    if not settings.print_fallback_enabled:
        for p in candidates:
            if p and p.is_active and (p.host or "").strip():
                return p
        return None

    for p in _active_printers(tenant_id):
        if _printer_usable(p, settings):
            return p
    actives = _active_printers(tenant_id)
    return actives[0] if actives else None


def resolve_staff_bill_printer(settings: RestaurantSettings) -> Printer | None:
    """
    Floor staff bill print target:
    settings.staff_bill_printer → resolve_bill_printer (cashier default).
    """
    if settings.staff_bill_printer_id:
        picked = _first_usable([settings.staff_bill_printer], settings)
        if picked:
            return picked
        if settings.staff_bill_printer and settings.staff_bill_printer.is_active:
            if (settings.staff_bill_printer.host or "").strip():
                if not settings.print_fallback_enabled:
                    return settings.staff_bill_printer
    return resolve_bill_printer(settings)

def _station_for_item(item: OrderItem, tenant_id) -> KitchenStation | None:
    menu: MenuItem | None = item.menu_item
    if menu is not None:
        station_id = getattr(menu, "station_id", None)
        if station_id:
            return KitchenStation.objects.filter(id=station_id, tenant_id=tenant_id).first()
        cat = menu.category
        cat_station_id = getattr(cat, "station_id", None) if cat is not None else None
        if cat_station_id:
            return KitchenStation.objects.filter(id=cat_station_id, tenant_id=tenant_id).first()
    return None


def build_print_payload(
    order: Order,
    settings: RestaurantSettings,
    items: list[OrderItem] | None = None,
    station_name: str | None = None,
) -> str:
    lines = [
        f"=== {settings.restaurant_name} ===",
    ]
    if station_name:
        lines.append(f"Station: {station_name}")
    lines.extend(
        [
            f"Table: {order.table.name}",
            f"Order: {str(order.id)[:8]}",
            f"Time: {order.placed_at.strftime('%I:%M:%S %p')}",
            "---",
        ]
    )
    for item in items if items is not None else list(order.items.all()):
        portion = (item.portion or "FULL").replace("_", " ")
        portion_bit = f" [{portion}]" if portion and portion != "FULL" else ""
        lines.append(f"{item.qty}x {item.name}{portion_bit}")
        if item.note and item.note.strip():
            lines.append(f"   ** {item.note.strip()}")
    if order.note and order.note.strip():
        lines.append("---")
        lines.append(f"TABLE NOTE: {order.note.strip()}")
    lines.append("---")
    lines.append(settings.restaurant_name)
    return "\n".join(lines)


def queue_kot_jobs(
    order: Order,
    settings: RestaurantSettings,
    *,
    client_key: str = "",
    training_mode: bool | None = None,
) -> list[PrintJob]:
    """
    Create durable PrintJobs routed by kitchen station + shop print settings.
    Training mode: mark DONE immediately without live print intent.
    """
    if training_mode is None:
        training_mode = bool(settings.training_mode)

    items = list(order.items.select_related("menu_item", "menu_item__category").all())
    if not items:
        return []

    groups: dict[tuple, list[OrderItem]] = defaultdict(list)
    station_names: dict[tuple, str] = {}
    for item in items:
        station = _station_for_item(item, order.tenant_id)
        preferred = station.printer if station is not None else None
        station_name = station.name if station is not None else None
        printer = resolve_kot_printer(settings, preferred=preferred)
        key = (
            str(printer.id) if printer else "none",
            str(station.id) if station else "default",
        )
        groups[key].append(item)
        station_names[key] = station_name or "Kitchen"

    jobs: list[PrintJob] = []
    for key, group_items in groups.items():
        printer_id, station_id = key
        printer = (
            Printer.objects.filter(id=printer_id).first()
            if printer_id != "none"
            else None
        )
        station = (
            KitchenStation.objects.filter(id=station_id).first()
            if station_id != "default"
            else None
        )
        payload = build_print_payload(
            order,
            settings,
            items=group_items,
            station_name=station_names[key],
        )
        job_key = f"{client_key}:{key[0]}:{key[1]}" if client_key else ""
        if job_key:
            existing = PrintJob.objects.filter(
                order=order, client_key=job_key, is_active=True
            ).first()
            if existing:
                jobs.append(existing)
                continue

        status = PrintJobStatus.DONE if training_mode else PrintJobStatus.QUEUED
        job = PrintJob.objects.create(
            order=order,
            printer=printer,
            station=station,
            kind=PrintJobKind.KOT,
            payload=payload,
            status=status,
            client_key=job_key,
            attempts=0 if not training_mode else 1,
        )
        jobs.append(job)
    return jobs


def build_bill_payload(
    *,
    settings: RestaurantSettings,
    table_name: str,
    lines: list[tuple[str, int, int]],  # name, qty, line_total
    subtotal: int,
    discount: int,
    taxable_value: int,
    tax: int,
    cgst: int,
    sgst: int,
    total: int,
    method: str,
    cgst_label: str = "CGST",
    sgst_label: str = "SGST",
    tax_inclusive: bool = False,
) -> str:
    out = [
        f"=== {settings.restaurant_name} ===",
        "CUSTOMER BILL",
        f"Table: {table_name}",
        "---",
    ]
    for name, qty, line_total in lines:
        out.append(f"{qty}x {name}")
        out.append(f"    Rs.{line_total}")
    out.append("---")
    out.append(f"Subtotal     Rs.{subtotal}")
    if discount:
        out.append(f"Discount    -Rs.{discount}")
    out.append(f"Taxable      Rs.{taxable_value}")
    if tax:
        tag = " (incl.)" if tax_inclusive else ""
        out.append(f"GST{tag}        Rs.{tax}")
        out.append(f"{sgst_label}         Rs.{sgst}")
        out.append(f"{cgst_label}         Rs.{cgst}")
    out.append(f"TOTAL        Rs.{total}")
    if method.upper() in ("DUE", "UNPAID", "BILL", ""):
        out.append("Status: DUE — pay at counter")
    else:
        out.append(f"Paid via: {method}")
    out.append("---")
    out.append("Thank you!")
    out.append(settings.restaurant_name)
    return "\n".join(out)


def queue_bill_job(
    *,
    order: Order,
    settings: RestaurantSettings,
    table_name: str,
    lines: list[tuple[str, int, int]],
    subtotal: int,
    discount: int,
    taxable_value: int,
    tax: int,
    cgst: int,
    sgst: int,
    total: int,
    method: str,
    client_key: str | None = None,
    for_staff: bool = False,
) -> PrintJob | None:
    if settings.training_mode:
        return None
    printer = (
        resolve_staff_bill_printer(settings) if for_staff else resolve_bill_printer(settings)
    )
    payload = build_bill_payload(
        settings=settings,
        table_name=table_name,
        lines=lines,
        subtotal=subtotal,
        discount=discount,
        taxable_value=taxable_value,
        tax=tax,
        cgst=cgst,
        sgst=sgst,
        total=total,
        method=method,
        cgst_label=settings.cgst_label,
        sgst_label=settings.sgst_label,
        tax_inclusive=bool(settings.tax_inclusive),
    )
    return PrintJob.objects.create(
        order=order,
        printer=printer,
        kind=PrintJobKind.BILL,
        payload=payload,
        status=PrintJobStatus.QUEUED,
        client_key=client_key or f"bill:{order.id}",
    )

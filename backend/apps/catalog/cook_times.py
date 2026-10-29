"""Cook times sheet (service-speed.md § 2): download every active item's cooking time switch
and minutes as one Excel sheet, fill it in, upload it back (.xlsx or .csv).

Upload is all-or-nothing: every row is checked first; any row error → ``SheetErrors`` (the
view answers 400 ``sheet_errors`` with ``[{row, message}]``) and nothing is saved.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.catalog.models import COOK_MINUTES_MAX, COOK_MINUTES_MIN, MenuItem
from apps.core.models import Tenant

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SHEET_TITLE = "Cook times"

COL_ID = "ID"
COL_ITEM = "Item"
COL_CATEGORY = "Category"
COL_COOKING = "Cooking time"
COL_MINUTES = "Minutes"
COL_LEARNED = "Learned now"
COLUMNS = (COL_ID, COL_ITEM, COL_CATEGORY, COL_COOKING, COL_MINUTES, COL_LEARNED)

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_ROWS = 3000  # filled data rows; a menu is a few hundred items
MAX_SCANNED_ROWS = 50_000  # rows read at all (blank formatted rows included)
MAX_ERRORS = 100  # row errors listed back (the rest are summed up in the last one)
AUDIT_MAX_ITEMS = 200

_YES = {"yes", "y", "true", "1", "on"}
_NO = {"no", "n", "false", "0", "off"}
MINUTES_ERROR = f"Minutes must be a whole number from {COOK_MINUTES_MIN} to {COOK_MINUTES_MAX}, or blank to learn from sales."


class SheetError(ValueError):
    """The file itself is unusable (type, size, header) → 400 ``validation_error``."""


class SheetErrors(ValueError):
    """Row errors → 400 ``sheet_errors``; ``errors`` = ``[{row, message}]``."""

    def __init__(self, errors: list[dict]):
        self.errors = errors
        n = len(errors)
        super().__init__(f"{n} row{'s' if n != 1 else ''} need fixing. Nothing was saved.")


@dataclass
class ImportResult:
    updated: int
    unchanged: int
    changes: list[dict]  # [{id, name, before: {...}, after: {...}}] for the audit


# --- download -----------------------------------------------------------------------------


def sheet_filename(tenant: Tenant) -> str:
    shop = slugify(tenant.slug or tenant.name or "shop") or "shop"
    return f"meelmate-cook-times-{shop}.xlsx"


def _active_items(tenant: Tenant):
    return (
        MenuItem.objects.for_tenant(tenant)
        .filter(is_active=True)
        .select_related("category")
        .order_by("category__sort_order", "category__name", "sort_order", "name")
    )


def build_sheet(tenant: Tenant) -> bytes:
    """One sheet, one row per active menu item (menu order). ``Learned now`` = the learned
    median when there are enough sales (else blank) — information only, never read back."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    from apps.orders.kitchen_times import normal_times_for_items

    items = list(_active_items(tenant))
    normals = normal_times_for_items(tenant, items)

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_TITLE
    ws.append(list(COLUMNS))
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for item in items:
        learned = normals[item.id].learned_minutes
        ws.append(
            [
                str(item.id),
                item.name,
                item.category.name if item.category_id else "",
                "Yes" if item.cooking_time else "No",
                item.cook_minutes,
                learned,
            ]
        )
    last = ws.max_row
    if last > 1:
        yes_no = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
        yes_no.error = "Type Yes or No"
        ws.add_data_validation(yes_no)
        yes_no.add(f"D2:D{last}")
        minutes = DataValidation(
            type="whole", operator="between", formula1=str(COOK_MINUTES_MIN),
            formula2=str(COOK_MINUTES_MAX), allow_blank=True,
        )
        minutes.error = MINUTES_ERROR
        ws.add_data_validation(minutes)
        minutes.add(f"E2:E{last}")
        grey = PatternFill("solid", fgColor="EEEEEE")
        for row in ws.iter_rows(min_row=2, min_col=6, max_col=6):
            row[0].fill = grey
    widths = {"A": 38, "B": 32, "C": 20, "D": 14, "E": 10, "F": 13}
    for col, width in widths.items():
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "B2"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# --- upload: read the file ----------------------------------------------------------------


def _norm_header(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def read_rows(upload) -> list[tuple[int, dict]]:
    """``[(sheet_row_number, {column: raw value})]`` for the non-blank data rows of an
    uploaded .xlsx / .csv (row 1 = header). Raises ``SheetError`` for an unusable file."""
    name = (getattr(upload, "name", "") or "").lower()
    size = getattr(upload, "size", None)
    if size is not None and size > MAX_UPLOAD_BYTES:
        raise SheetError("The file is too big (2 MB at most). Upload the cook times sheet.")
    data = upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise SheetError("The file is too big (2 MB at most). Upload the cook times sheet.")
    if not data:
        raise SheetError("The file is empty.")
    if name.endswith(".csv"):
        table = _csv_table(data)
    elif name.endswith(".xlsx") or data[:2] == b"PK":
        table = _xlsx_table(data)
    else:
        raise SheetError("Upload the sheet as .xlsx (Excel) or .csv.")

    header = next(table, None)
    if header is None:
        raise SheetError("The sheet is empty: keep the header row (ID, Item, Cooking time, Minutes).")
    wanted = {_norm_header(c): c for c in COLUMNS}
    index: dict[str, int] = {}
    for i, cell in enumerate(header):
        key = wanted.get(_norm_header(cell))
        if key and key not in index:
            index[key] = i
    if COL_ID not in index and COL_ITEM not in index:
        raise SheetError("The header row needs an ID or Item column (download the sheet to see the columns).")
    if COL_COOKING not in index and COL_MINUTES not in index:
        raise SheetError("The header row needs a Cooking time or Minutes column.")

    rows: list[tuple[int, dict]] = []
    for number, raw in enumerate(table, start=2):
        values = {col: (raw[i] if i < len(raw) else None) for col, i in index.items()}
        if all(_blank(v) for v in values.values()):
            continue
        if len(rows) >= MAX_ROWS:
            raise SheetError(f"The sheet has more than {MAX_ROWS} rows.")
        rows.append((number, values))
    return rows


def _csv_table(data: bytes):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise SheetError("Could not read the .csv file. Save it as CSV UTF-8 and try again.") from exc
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return iter(list(csv.reader(io.StringIO(text), dialect)))


def _xlsx_table(data: bytes):
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # zip / xml errors: not a real .xlsx
        raise SheetError("Could not read the Excel file. Upload the .xlsx you downloaded.") from exc
    ws = wb[SHEET_TITLE] if SHEET_TITLE in wb.sheetnames else wb.worksheets[0]

    def rows():
        try:
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i > MAX_SCANNED_ROWS:
                    raise SheetError(f"The sheet has more than {MAX_ROWS} rows.")
                yield list(row)
        finally:
            wb.close()

    return rows()


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


# --- upload: check and save ---------------------------------------------------------------


def _parse_cooking(value):
    """Yes / No / blank → True / False / None (unchanged); anything else → ValueError."""
    if _blank(value):
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().casefold()
    if isinstance(value, (int, float)) and value in (0, 1):
        text = str(int(value))
    if text in _YES:
        return True
    if text in _NO:
        return False
    raise ValueError("Cooking time must be Yes or No (or blank to keep it).")


_CLEAR = object()


def _parse_minutes(value):
    """Blank → ``_CLEAR`` (learn from sales); whole 1–180 → int; else ValueError."""
    if _blank(value):
        return _CLEAR
    if isinstance(value, bool):
        raise ValueError(MINUTES_ERROR)
    if isinstance(value, (int, float)):
        number = value
    else:
        text = str(value).strip()
        if not re.fullmatch(r"\d+(\.0+)?", text):
            raise ValueError(MINUTES_ERROR)
        number = float(text)
    if number != int(number) or not COOK_MINUTES_MIN <= int(number) <= COOK_MINUTES_MAX:
        raise ValueError(MINUTES_ERROR)
    return int(number)


def _short(value, limit: int = 40) -> str:
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def import_rows(tenant: Tenant, rows: list[tuple[int, dict]]) -> ImportResult:
    """Check every row, then save the changed items — one transaction, the shop's active
    items locked while it runs. Rows match this shop's active items by ID, else by exact
    name (case-insensitive) when unique. Raises ``SheetErrors`` (nothing saved) when any
    row is wrong."""
    with transaction.atomic():
        items = list(
            MenuItem.objects.for_tenant(tenant).filter(is_active=True).select_for_update()
        )
        plan = _plan_rows(items, rows)
        changed: list[MenuItem] = []
        changes: list[dict] = []
        for item, cooking, minutes in plan:
            before = {"cooking_time": item.cooking_time, "cook_minutes": item.cook_minutes}
            if cooking is not None:
                item.cooking_time = cooking
            if minutes is _CLEAR:
                item.cook_minutes = None
            elif minutes is not None:
                item.cook_minutes = minutes
            after = {"cooking_time": item.cooking_time, "cook_minutes": item.cook_minutes}
            if after != before:
                changed.append(item)
                changes.append(
                    {"id": str(item.id), "name": item.name, "before": before, "after": after}
                )
        if changed:
            now = timezone.now()
            for item in changed:
                item.updated_at = now
            MenuItem.objects.bulk_update(changed, ["cooking_time", "cook_minutes", "updated_at"])
    return ImportResult(updated=len(changed), unchanged=len(plan) - len(changed), changes=changes)


def _plan_rows(items: list[MenuItem], rows: list[tuple[int, dict]]) -> list[tuple]:
    """``[(item, cooking | None, minutes | _CLEAR | None)]`` per row; ``SheetErrors`` when
    any row does not match one item or has a bad value."""
    by_id = {item.id: item for item in items}
    by_name: dict[str, list[MenuItem]] = {}
    for item in items:
        by_name.setdefault(item.name.strip().casefold(), []).append(item)

    errors: list[dict] = []
    seen: dict = {}  # item id → first row
    plan: list[tuple] = []

    for number, values in rows:
        raw_id, raw_name = values.get(COL_ID), values.get(COL_ITEM)
        if not _blank(raw_id):
            try:
                item = by_id.get(UUID(str(raw_id).strip()))
            except ValueError:
                item = None
            if item is None:
                errors.append({
                    "row": number,
                    "message": "No item on this menu has this ID. Keep the ID column as downloaded.",
                })
                continue
        elif not _blank(raw_name):
            found = by_name.get(str(raw_name).strip().casefold(), [])
            if not found:
                errors.append({"row": number, "message": f"No menu item called \"{_short(raw_name)}\"."})
                continue
            if len(found) > 1:
                errors.append({
                    "row": number,
                    "message": f"{len(found)} items are called \"{_short(raw_name)}\". "
                    "Fill in the ID column for this row.",
                })
                continue
            item = found[0]
        else:
            errors.append({"row": number, "message": "Fill in the ID or the Item name."})
            continue

        if item.id in seen:
            errors.append({"row": number, "message": f"{item.name} is already on row {seen[item.id]}."})
            continue
        seen[item.id] = number

        row_errors = []
        cooking = None
        minutes = None  # None = no Minutes column (unchanged)
        if COL_COOKING in values:
            try:
                cooking = _parse_cooking(values[COL_COOKING])
            except ValueError as exc:
                row_errors.append(str(exc))
        if COL_MINUTES in values:
            try:
                minutes = _parse_minutes(values[COL_MINUTES])
            except ValueError as exc:
                row_errors.append(str(exc))
        if row_errors:
            errors.append({"row": number, "message": " ".join(row_errors)})
            continue
        plan.append((item, cooking, minutes))

    if errors:
        if len(errors) > MAX_ERRORS:
            extra = len(errors) - MAX_ERRORS
            errors = errors[:MAX_ERRORS] + [{"row": 0, "message": f"…and {extra} more rows to fix."}]
        raise SheetErrors(errors)
    return plan

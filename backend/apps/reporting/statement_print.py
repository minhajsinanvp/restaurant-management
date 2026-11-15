"""Reports › Print › **Print on bill printer** (reporting.md § Print on bill printer, 2026-11-15).

The web already builds the sales statement sheet (``lib/admin/salesStatement.ts``); it sends the
lines here and the server queues them as a ``sales_statement`` job for the branch's bill printer
(print app >= 1.3.0). Nothing is computed or stored besides the job.
"""
from __future__ import annotations

from typing import Any

TEXT_MAX = 120
NAME_MAX = 160
MAX_SECTIONS = 4
MAX_ROWS = 20
MAX_ITEMS = 600
MAX_PERIOD_LINES = 3


class StatementError(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def _text(value: Any, field: str, *, required: bool = False, max_len: int = TEXT_MAX) -> str:
    if value is None:
        value = ""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise StatementError(field, f"{field} must be text")
    text = str(value).strip()
    if required and not text:
        raise StatementError(field, f"{field} is required")
    if len(text) > max_len:
        raise StatementError(field, f"{field} is longer than {max_len} characters")
    return text


def _list(value: Any, field: str, *, max_len: int, min_len: int = 0) -> list:
    if value is None:
        value = []
    if not isinstance(value, list):
        raise StatementError(field, f"{field} must be a list")
    if not min_len <= len(value) <= max_len:
        raise StatementError(field, f"{field} needs {min_len} to {max_len} entries")
    return value


def clean_statement(data: Any) -> dict:
    """The job payload from the web's sheet, or ``StatementError`` naming the bad field."""
    if not isinstance(data, dict):
        raise StatementError("body", "Send the statement as an object")
    sections = []
    for i, sec in enumerate(_list(data.get("sections"), "sections", max_len=MAX_SECTIONS, min_len=1)):
        if not isinstance(sec, dict):
            raise StatementError(f"sections[{i}]", "Each section must be an object")
        rows = []
        for j, row in enumerate(_list(sec.get("rows"), f"sections[{i}].rows", max_len=MAX_ROWS)):
            if not isinstance(row, dict):
                raise StatementError(f"sections[{i}].rows[{j}]", "Each row must be an object")
            rows.append(
                {
                    "label": _text(row.get("label"), f"sections[{i}].rows[{j}].label", required=True),
                    "value": _text(row.get("value"), f"sections[{i}].rows[{j}].value"),
                    "strong": bool(row.get("strong")),
                }
            )
        sections.append({"heading": _text(sec.get("heading"), f"sections[{i}].heading"), "rows": rows})
    items = []
    for k, item in enumerate(_list(data.get("items"), "items", max_len=MAX_ITEMS)):
        if not isinstance(item, dict):
            raise StatementError(f"items[{k}]", "Each item must be an object")
        items.append(
            {
                "name": _text(item.get("name"), f"items[{k}].name", required=True, max_len=NAME_MAX),
                "qty": _text(item.get("qty"), f"items[{k}].qty"),
                "amount": _text(item.get("amount"), f"items[{k}].amount"),
            }
        )
    period = [
        _text(line, f"period_lines[{n}]", required=True)
        for n, line in enumerate(
            _list(data.get("period_lines"), "period_lines", max_len=MAX_PERIOD_LINES, min_len=1)
        )
    ]
    return {
        "doc": "sales_statement",
        "title": "SALES STATEMENT",
        "shop_name": _text(data.get("shop_name"), "shop_name", required=True),
        "branch_name": _text(data.get("branch_name"), "branch_name"),
        "period_lines": period,
        "printed_at": _text(data.get("printed_at"), "printed_at"),
        "sections": sections,
        "items_heading": _text(data.get("items_heading") or "Items sold", "items_heading"),
        "items": items,
        "items_note": _text(data.get("items_note"), "items_note"),
        "items_top_only": bool(data.get("items_top_only")),
        "footer": "Printed from MeelMate",
    }

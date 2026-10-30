"""Named groups of audit actions: the viewer's ``?group=`` and the reports that count them
(audit.md § Voids group, reporting.md § Voids)."""
from __future__ import annotations

#: Every way items come off an order or a bill. One row = one void (the day report's
#: ``voids_count``). Discarding an open bill (``invoice.discard``) is not one: its lines go
#: back to the order.
VOID_ACTIONS: tuple[str, ...] = (
    "order.line.void",
    "order.cancel",
    "order.line.quantity_decrease",
    "invoice.remove_items",
)

ACTION_GROUPS: dict[str, tuple[str, ...]] = {"voids": VOID_ACTIONS}

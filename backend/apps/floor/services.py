from apps.floor.models import DiningTable, TableGroup, TableGroupKind, TableStatus


def tables_in_group(table: DiningTable) -> list[DiningTable]:
    if table.group_id:
        return list(table.group.tables.order_by("sort_order", "name"))
    return [table]


def table_ids_in_group(table: DiningTable) -> list:
    return [t.id for t in tables_in_group(table)]


def primary_table_for(table: DiningTable) -> DiningTable:
    if table.group_id and table.group.primary_table_id:
        return table.group.primary_table
    return table


def sync_group_status(table: DiningTable, status: str) -> None:
    if not table.group_id:
        table.status = status
        table.save(update_fields=["status", "updated_at"])
        return
    kind = table.group.kind
    if kind in (TableGroupKind.FAMILY, TableGroupKind.COMBINED):
        DiningTable.objects.filter(group_id=table.group_id).update(status=status)
        table.status = status
    else:
        table.status = status
        table.save(update_fields=["status", "updated_at"])


def refresh_table_occupancy(table: DiningTable) -> None:
    """
    Derive FREE / OCCUPIED / BILLING from open kitchen orders.

    SENT + READY + TAKEN → OCCUPIED (cooking or on the way)
    SERVED only → BILLING (food done, bill pending)
    no open orders → FREE
    """
    from apps.orders.models import Order, OrderStatus

    ids = table_ids_in_group(table)
    open_statuses = set(
        Order.objects.filter(
            tenant_id=table.tenant_id,
            table_id__in=ids,
            status__in=[
                OrderStatus.OPEN,
                OrderStatus.SENT,
                OrderStatus.READY,
                OrderStatus.TAKEN,
                OrderStatus.SERVED,
            ],
        ).values_list("status", flat=True)
    )
    if not open_statuses:
        sync_group_status(table, TableStatus.FREE)
    elif open_statuses & {
        OrderStatus.OPEN,
        OrderStatus.SENT,
        OrderStatus.READY,
        OrderStatus.TAKEN,
    }:
        sync_group_status(table, TableStatus.OCCUPIED)
    else:
        sync_group_status(table, TableStatus.BILLING)


def is_table_selectable(table: DiningTable) -> bool:
    if table.is_shareable or (
        table.group_id and table.group.kind == TableGroupKind.SHARED
    ):
        return table.status in (TableStatus.FREE, TableStatus.OCCUPIED)
    return table.status == TableStatus.FREE


def group_display_name(table: DiningTable) -> str | None:
    if not table.group_id:
        return None
    return table.group.name

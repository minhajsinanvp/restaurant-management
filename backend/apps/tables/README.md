# Tables

Dining tables + light reservations. Types: `docs/v2/types/tables.md`.

## Endpoints

- `/api/v1/tables/`
- `/api/v1/tables/floor/`
- `/api/v1/tables/reservations/`

## Busy tables

A table is busy when it is the primary table **or** a linked (`orders.OrderTable`) table of an
active order: `current_order_for_table`, `table_is_busy`, `release_table_if_idle`, the floor
snapshot (`joined_with`, `is_linked`) and `deactivate_table` all follow links (table-moves.md).

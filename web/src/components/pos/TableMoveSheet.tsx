"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";

import { nameWithModifiers } from "@/lib/lineModifiers";
import { api, ApiError } from "@/lib/pos/api";
import { IDEMPOTENCY_HEADER, newClientUuid } from "@/lib/pos/offline/outbox";
import {
  activeOrderTargets,
  confirmCopy,
  doneMessage,
  freeTableTargets,
  isLineMovable,
  movableLineIds,
  moveLinesNavigateTo,
  orderPlaceLabel,
  TABLE_MOVES_OFFLINE_MESSAGE,
  tableMoveRequest,
  type ConfirmCopy,
  type MoveLinesResult,
  type OrderTarget,
  type TableMoveAction,
  type TableMoveRequest,
  type TableTarget,
} from "@/lib/pos/tableMoves";
import type { FloorRow, Order } from "@/lib/pos/types";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { isOnline, useOnline } from "@/lib/ui/useOnline";
import { useDialog } from "@/lib/useDialog";

type Tab = "table" | "merge" | "items";

const TABS: ReadonlyArray<readonly [Tab, string]> = [
  ["table", "Move table"],
  ["merge", "Merge"],
  ["items", "Move items"],
];

export type TableMoveOutcome =
  | { kind: "move_table" | "merge"; order: Order; message: string }
  | {
      kind: "move_lines";
      from: Order;
      to: Order;
      movedLineIds: string[];
      message: string;
      /** Set when the source was emptied (now `merged`): open the target ticket. */
      navigateTo: string | null;
    };

/** A picked target waiting for confirm. One Idempotency-Key per pick, reused on retry. */
type Pending = { action: TableMoveAction; key: string; copy: ConfirmCopy };

function isNetworkError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.code === "network_error");
}

/** Staff-readable text; ApiError messages already carry "(Ref: <request_id>)". */
function errorText(err: unknown, fallback: string): string {
  if (isNetworkError(err)) return TABLE_MOVES_OFFLINE_MESSAGE;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

/**
 * Move / merge sheet for an active ticket (docs/v2/types/table-moves.md § POS UI):
 * **Move table** (free tables; reserved ones flagged, the API decides), **Merge** another
 * active ticket into this one, or **Move items** (the ticket's ticked lines, pre-selected)
 * to a free table or another ticket. Every pick goes through a confirm step that names the
 * effect. Online only — never queued; offline shows "Table moves need a connection".
 *
 * Keyboard: Esc goes back from the confirm step (closes from the list), Enter confirms,
 * Tab stays inside, focus returns to the picked target on Back and to the opener on close.
 */
export function TableMoveSheet({
  order,
  initialLineIds,
  money,
  onClose,
  onDone,
}: {
  order: Order;
  /** Lines ticked on the ticket (for "Bill selected"); pre-selected under Move items. */
  initialLineIds: Iterable<string>;
  money: (v: string | number | null | undefined) => string;
  onClose: () => void;
  onDone: (outcome: TableMoveOutcome) => void;
}) {
  const titleId = useId();
  const confirmTitleId = useId();
  const confirmDescId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const backRef = useRef<HTMLButtonElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const online = useOnline();

  const [lineIds, setLineIds] = useState<Set<string>>(
    () => new Set(movableLineIds(order, initialLineIds)),
  );
  const [tab, setTab] = useState<Tab>(() => (lineIds.size > 0 ? "items" : "table"));
  const [floor, setFloor] = useState<FloorRow[] | null>(null);
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const close = useCallback(() => {
    if (busy) return;
    if (pending) {
      setPending(null);
      setError(null);
      return;
    }
    onClose();
  }, [busy, pending, onClose]);

  useDialog(sheetRef, close, { canClose: !busy });
  const backdrop = useBackdropDismiss(onClose, !busy);

  const loadTargets = useCallback(async () => {
    setLoading(true);
    try {
      const [f, o] = await Promise.all([
        api<FloorRow[]>("/tables/floor/"),
        api<Order[]>("/orders/?active=1"),
      ]);
      setFloor(f);
      setOrders(o);
      setLoadError(null);
    } catch (err) {
      setLoadError(errorText(err, "Could not load tables and tickets"));
    } finally {
      setLoading(false);
    }
  }, []);

  // Fresh floor + tickets each time the sheet opens (and when the connection comes back).
  // (`useOnline` starts true on first render; ask the browser too.)
  useEffect(() => {
    if (online && isOnline()) void loadTargets();
  }, [online, loadTargets]);

  // Confirm step: focus its main button (Back when offline). Back: return to the target.
  const wasPending = useRef(false);
  useEffect(() => {
    if (pending) {
      wasPending.current = true;
      const btn = confirmRef.current && !confirmRef.current.disabled ? confirmRef.current : backRef.current;
      btn?.focus();
    } else if (wasPending.current) {
      wasPending.current = false;
      const el = returnFocusRef.current;
      if (el?.isConnected) el.focus();
    }
  }, [pending]);

  const tables = useMemo(() => (floor ? freeTableTargets(floor, order) : []), [floor, order]);
  const tickets = useMemo(() => (orders ? activeOrderTargets(orders, order) : []), [orders, order]);
  const pickable = useMemo(() => order.lines.filter((l) => l.status !== "void"), [order.lines]);
  // Re-filter on every render: a background refresh may have billed or removed a line.
  const selected = useMemo(() => movableLineIds(order, lineIds), [order, lineIds]);
  const movableCount = useMemo(() => pickable.filter(isLineMovable).length, [pickable]);
  const ready = floor !== null && orders !== null;
  const place = orderPlaceLabel(order);

  /** `from` = the tapped target; Back refocuses it (Safari doesn't focus buttons on click). */
  function choose(action: TableMoveAction, from: HTMLElement) {
    if (busy) return;
    returnFocusRef.current = from;
    setError(null);
    setPending({ action, key: newClientUuid(), copy: confirmCopy(order, action, floor ?? []) });
  }

  function toggleLine(id: string) {
    setLineIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAll() {
    setLineIds(
      selected.length === movableCount
        ? new Set()
        : new Set(pickable.filter(isLineMovable).map((l) => l.id)),
    );
  }

  async function run() {
    if (!pending || busy) return;
    if (!isOnline()) {
      setError(TABLE_MOVES_OFFLINE_MESSAGE);
      return;
    }
    let req: TableMoveRequest;
    try {
      req = tableMoveRequest(order.id, pending.action);
    } catch (err) {
      setError(errorText(err, "Pick a target first"));
      return;
    }
    setBusy(true);
    setError(null);
    // Direct call, never the outbox. The key makes a retry after a lost response safe.
    const headers = { [IDEMPOTENCY_HEADER]: pending.key };
    try {
      if (req.kind === "move_lines") {
        const res = await api<MoveLinesResult>(req.path, { method: "POST", body: req.body, headers });
        onDone({
          kind: "move_lines",
          from: res.from_order,
          to: res.to_order,
          movedLineIds: req.body.line_ids,
          message: doneMessage(pending.action, res),
          navigateTo: moveLinesNavigateTo(res),
        });
      } else {
        const res = await api<Order>(req.path, { method: "POST", body: req.body, headers });
        onDone({ kind: req.kind, order: res, message: doneMessage(pending.action, res) });
      }
    } catch (err) {
      setError(errorText(err, "Move failed"));
      // The refusal usually means the floor changed ("T5 has ORD-0042 open"): refresh lists.
      if (!isNetworkError(err)) void loadTargets();
    } finally {
      setBusy(false);
    }
  }

  const pickDisabled = busy || !online || !ready;
  const offlineNote = !online ? (
    <div className="tm-offline" role="status">
      {TABLE_MOVES_OFFLINE_MESSAGE}
    </div>
  ) : null;

  function tableGrid(onPick: (t: TableTarget, from: HTMLElement) => void, disabled: boolean, label: string) {
    if (ready && tables.length === 0) {
      return <p className="muted tm-empty">No free tables right now.</p>;
    }
    return (
      <ul className="tm-tables" aria-label={label}>
        {tables.map((t) => (
          <li key={t.id}>
            <button
              type="button"
              className="tm-table"
              data-reserved={t.reserved || undefined}
              disabled={disabled}
              onClick={(e) => onPick(t, e.currentTarget)}
            >
              <span className="tm-table__code">{t.code}</span>
              <span className="tm-table__meta">
                {t.name && t.name !== t.code ? `${t.name} · ` : ""}
                {t.capacity} seats
              </span>
              {t.reserved ? <span className="tm-table__hint">Reserved · booking hold may apply</span> : null}
            </button>
          </li>
        ))}
      </ul>
    );
  }

  function ticketList(onPick: (o: OrderTarget, from: HTMLElement) => void, disabled: boolean, label: string) {
    if (ready && tickets.length === 0) {
      return <p className="muted tm-empty">No other open tickets in this shop.</p>;
    }
    return (
      <ul className="tm-tickets" aria-label={label}>
        {tickets.map((o) => (
          <li key={o.id}>
            <button
              type="button"
              className="tm-ticket"
              disabled={disabled}
              onClick={(e) => onPick(o, e.currentTarget)}
            >
              <span className="tm-ticket__place">{o.label}</span>
              <span className="tm-ticket__meta">
                {o.number} · {o.itemCount} item{o.itemCount === 1 ? "" : "s"}
              </span>
              <strong className="tm-ticket__total">{money(o.total)}</strong>
            </button>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel tm-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={pending ? confirmTitleId : titleId}
        aria-describedby={pending ? confirmDescId : undefined}
        aria-busy={busy || undefined}
        tabIndex={-1}
      >
        {/* List step stays mounted (hidden) under the confirm step so Back can refocus the pick. */}
        <div hidden={!!pending}>
          <h2 id={titleId} className="tm-title">
            Move / merge {order.number}
          </h2>
          <p className="muted tm-sub">{place}</p>

          <div className="tm-tabs" role="group" aria-label="What to do">
            {TABS.map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`pay-chip${tab === id ? " is-active" : ""}`}
                aria-pressed={tab === id}
                onClick={() => setTab(id)}
              >
                {label}
                {id === "items" && selected.length ? ` (${selected.length})` : ""}
              </button>
            ))}
          </div>

          {offlineNote}
          {loadError ? (
            <div className="add-sheet-error tm-load-error" role="alert">
              <span>{loadError}</span>
              <button type="button" className="btn btn-ghost" disabled={loading || !online} onClick={() => void loadTargets()}>
                Try again
              </button>
            </div>
          ) : null}
          {!ready && !loadError && online ? (
            <p className="muted tm-empty" role="status">
              Loading tables and tickets…
            </p>
          ) : null}

          {tab === "table" ? (
            <section className="tm-section" aria-labelledby={`${titleId}-table`}>
              <h3 id={`${titleId}-table`} className="tm-heading">
                Move this ticket to a free table
              </h3>
              {tableGrid((t, from) => choose({ kind: "move_table", table: t }, from), pickDisabled, "Free tables")}
            </section>
          ) : null}

          {tab === "merge" ? (
            <section className="tm-section" aria-labelledby={`${titleId}-merge`}>
              <h3 id={`${titleId}-merge`} className="tm-heading">
                Merge into this ticket
              </h3>
              <p className="muted tm-hint">
                Pick a ticket to bring into {order.number}. Its items move here and its table joins
                this one.
              </p>
              {ticketList((o, from) => choose({ kind: "merge", sources: [o] }, from), pickDisabled, "Open tickets")}
            </section>
          ) : null}

          {tab === "items" ? (
            <section className="tm-section" aria-labelledby={`${titleId}-items`}>
              <div className="tm-items-head">
                <h3 id={`${titleId}-items`} className="tm-heading">
                  Items to move
                </h3>
                {movableCount > 1 ? (
                  <button type="button" className="btn btn-ghost tm-all" disabled={busy} onClick={toggleAll}>
                    {selected.length === movableCount ? "Clear" : "Select all"}
                  </button>
                ) : null}
              </div>
              {pickable.length === 0 ? (
                <p className="muted tm-empty">No items on this ticket yet.</p>
              ) : (
                <ul className="tm-lines">
                  {pickable.map((line) => {
                    const onBill = !isLineMovable(line);
                    const label = `${Number(line.quantity)}× ${nameWithModifiers(line.name_snapshot, line.modifiers)}`;
                    return (
                      <li key={line.id} className={onBill ? "is-disabled" : undefined}>
                        <label className="tm-line">
                          <input
                            type="checkbox"
                            checked={!onBill && lineIds.has(line.id)}
                            disabled={onBill || busy}
                            onChange={() => toggleLine(line.id)}
                          />
                          <span className="tm-line__copy">
                            <span className="tm-line__name">{label}</span>
                            <span className="tm-line__meta">
                              {onBill ? "On a bill: can't move" : line.status}
                              {line.seat ? ` · seat ${line.seat}` : ""}
                            </span>
                          </span>
                        </label>
                      </li>
                    );
                  })}
                </ul>
              )}
              {selected.length === 0 && movableCount > 0 ? (
                <p className="muted tm-hint" role="status">
                  Tick the items to move, then pick where they go.
                </p>
              ) : null}
              <h3 className="tm-heading">To a free table</h3>
              {tableGrid(
                (t, from) => choose({ kind: "move_lines", lineIds: selected, target: t }, from),
                pickDisabled || selected.length === 0,
                "Free tables for the items",
              )}
              <h3 className="tm-heading">To an open ticket</h3>
              {ticketList(
                (o, from) => choose({ kind: "move_lines", lineIds: selected, target: o }, from),
                pickDisabled || selected.length === 0,
                "Open tickets for the items",
              )}
            </section>
          ) : null}

          <div className="tm-footer">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClose}>
              Close
            </button>
          </div>
        </div>

        {pending ? (
          <div className="tm-confirm">
            <h2 id={confirmTitleId} className="tm-title">
              {pending.copy.title}
            </h2>
            <div id={confirmDescId}>
              {pending.copy.details.map((d) => (
                <p key={d} className="tm-detail">
                  {d}
                </p>
              ))}
            </div>
            {offlineNote}
            {error ? (
              <div className="add-sheet-error" role="alert">
                {error}
              </div>
            ) : null}
            <div className="tm-footer tm-footer--confirm">
              <button ref={backRef} type="button" className="btn btn-ghost" disabled={busy} onClick={close}>
                Back
              </button>
              <button
                ref={confirmRef}
                type="button"
                className="btn btn-primary"
                disabled={busy || !online}
                onClick={() => void run()}
                data-dialog-primary
              >
                {busy ? "Moving…" : pending.copy.confirmLabel}
              </button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

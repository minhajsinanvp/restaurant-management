"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AddItemSheet } from "@/components/pos/AddItemSheet";
import { BillStrip } from "@/components/pos/BillStrip";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PosThumb } from "@/components/pos/PosThumb";
import { BillNoChargeButton, billHasPayments } from "@/components/pos/BillNoChargeButton";
import { BillSummary, TicketSubtotal } from "@/components/pos/BillSummary";
import { BuyerDetailsButton } from "@/components/pos/BuyerDetailsSheet";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { KitchenNoteSheet, type KitchenNoteSaved } from "@/components/pos/KitchenNoteSheet";
import { KotPrintStatus } from "@/components/pos/KotPrintStatus";
import { LineDiscountSheet } from "@/components/pos/LineDiscountSheet";
import { MergedTicketView } from "@/components/pos/MergedTicketView";
import { ParcelToggle, type ParcelOutcome } from "@/components/pos/ParcelToggle";
import { PricingBox, type PricingType } from "@/components/pos/PricingBox";
import { PosTopBar } from "@/components/pos/PosTopBar";
import { ShortcutHelp } from "@/components/pos/ShortcutHelp";
import { TableMoveSheet, type TableMoveOutcome } from "@/components/pos/TableMoveSheet";
import { TicketLineRow } from "@/components/pos/TicketLineRow";
import { TokenBadge } from "@/components/pos/TokenBadge";
import { nameWithModifiers } from "@/lib/lineModifiers";
import { applyAvailability, isUnavailable, unavailableItemId } from "@/lib/menuAvailability";
import { addMoney, formatCurrency } from "@/lib/money";
import { isOrderActive, isOrderClosed, isOrderMerged } from "@/lib/orderStatus";
import { displayBillNumber, isProvisionalNumber } from "@/lib/receipt";
import { CANCEL_REASONS, ReasonSheet, VOID_REASONS } from "@/components/pos/ReasonSheet";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { api, ApiError } from "@/lib/pos/api";
import {
  adjustmentTotals,
  canAdjustLine,
  LINE_DISCOUNT_OFFLINE_MESSAGE,
} from "@/lib/pos/lineDiscounts";
import { withLineKitchenNote } from "@/lib/pos/kitchenNotes";
import { compactPriceText, groupMenuRows, prefersMenuList } from "@/lib/pos/quickBill";
import {
  isParcelOrder,
  PARCEL_NO_BILLING_MESSAGE,
  parcelMessage,
  previewTicketPacking,
  shopChargesPacking,
} from "@/lib/pos/packing";
import { loadCache, saveCache } from "@/lib/pos/offline/cache";
import {
  INVOICE_RESOLVED_EVENT,
  type InvoiceResolved,
} from "@/lib/pos/offline/invoiceResolved";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import { listOutboxJobs, newClientUuid } from "@/lib/pos/offline/outbox";
import {
  invoiceLockedMessage,
  isInvoiceLocked,
  paymentAttemptKey,
  settlePaymentAttempt,
} from "@/lib/pos/payments";
import {
  outboxJobsForOrder,
  pendingSyncMessage,
  TABLE_MOVES_OFFLINE_MESSAGE,
} from "@/lib/pos/tableMoves";
import { usePosShopShape } from "@/lib/pos/printGate";
import { usePosSession } from "@/lib/pos/usePosSession";
import { isManagerRole } from "@/lib/roles";
import { waiterLabel } from "@/lib/staffRef";
import type {
  CatalogCategory,
  Invoice,
  KitchenNote,
  MenuItem,
  Order,
} from "@/lib/pos/types";
import { POS_KEYS, useShortcuts } from "@/lib/ui/shortcuts";
import { isOnline, useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

type PayMethod = "cash" | "upi" | "card";
type MenuVariant = MenuItem["variants"][number];

/** Background refresh of an open ticket (KDS status changes, other devices). */
const TICKET_POLL_MS = 15000;

/** Shown instead of queueing: a fired-line cut needs a manager PIN, which needs the server. */
const OFFLINE_FIRED_CUT_MESSAGE =
  "You're offline. Reducing or voiding an item already sent to the kitchen needs a manager PIN, so it can't be queued. Reconnect and try again, or tell the kitchen directly.";

function lineHasInvoice(line: { invoice?: string | null }): boolean {
  return Boolean(line.invoice);
}

function isNetworkError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.code === "network_error");
}

const ORDER_STATUS_LABEL: Record<string, string> = {
  open: "Open",
  in_kitchen: "In kitchen",
  ready: "Ready",
  served: "Served",
  billed: "Billed",
  closed: "Closed",
  cancelled: "Cancelled",
  merged: "Merged",
};

export default function TicketPage() {
  const params = useParams<{ orderId: string }>();
  const router = useRouter();
  const orderId = params.orderId;

  const [order, setOrder] = useState<Order | null>(null);
  const [menu, setMenu] = useState<MenuItem[]>([]);
  const [categories, setCategories] = useState<CatalogCategory[]>([]);
  const [menuCategory, setMenuCategory] = useState<string>("all");
  const [menuQuery, setMenuQuery] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  /** Bumped after each online send-kitchen → KotPrintStatus watches the new KOTs. */
  const [kotSends, setKotSends] = useState(0);
  const [payMethod, setPayMethod] = useState<PayMethod>("cash");
  const [upiRef, setUpiRef] = useState("");
  const [payAmount, setPayAmount] = useState("");
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [seatPick, setSeatPick] = useState("");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [pickItem, setPickItem] = useState<MenuItem | null>(null);
  /** Per-variant qty when item has 2+ sizes; single key `_` for plain/one-size. */
  const [pickQtys, setPickQtys] = useState<Record<string, number>>({});
  const [voidTarget, setVoidTarget] = useState<{ id: string; name: string } | null>(
    null,
  );
  const [cancelSheetOpen, setCancelSheetOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  /** Move / merge sheet (table-moves.md); online only. */
  const [moveOpen, setMoveOpen] = useState(false);
  /** Line whose Discount / NC sheet is open (line-discounts.md); online only. */
  const [discountLineId, setDiscountLineId] = useState<string | null>(null);
  /** Kitchen-note presets (kitchen-notes.md); null = older API / never fetched → no notes UI. */
  const [kitchenNotes, setKitchenNotes] = useState<KitchenNote[] | null>(null);
  /** Pending line whose kitchen-note sheet is open (queued offline like qty changes). */
  const [noteLineId, setNoteLineId] = useState<string | null>(null);
  /** Lowering qty on a line already sent to the kitchen = partial void (reason + PIN). */
  const [qtyCut, setQtyCut] = useState<
    { id: string; name: string; from: number; to: number } | null
  >(null);
  /** In-app confirm for leaving with an open bill (replaces window.confirm). */
  /** Leaving with an open bill: part-paid or printed (the guest has it) stays open; else discard. */
  const [leavePrompt, setLeavePrompt] = useState<null | "paid" | "printed" | "discard">(null);
  /** The top-bar / strip tap held by the leave prompt, and the flag that lets its replay through. */
  const leaveClick = useRef<HTMLElement | null>(null);
  const leaveReplay = useRef(false);
  const [discType, setDiscType] = useState<PricingType>("none");
  const [discValue, setDiscValue] = useState("");
  const [discReason, setDiscReason] = useState("");
  const [scType, setScType] = useState<PricingType>("none");
  const [scValue, setScValue] = useState("");
  const [waitersCanBill, setWaitersCanBill] = useState(true);
  /** Shop charges packing on parcel orders (packing-charge.md) → Parcel chip + preview. */
  const [packingOn, setPackingOn] = useState(false);
  const session = usePosSession();
  // Counter shop: no tables → one bill per ticket; no kitchen → nothing to send (pos.md § Counter
  // ticket). Unknown (loading, offline) keeps every control.
  const shape = usePosShopShape();
  const noTables = shape?.tables === false;
  const noKitchen = shape?.kitchen === false;
  const online = useOnline();
  const searchRef = useRef<HTMLInputElement>(null);
  const checkHeadingRef = useRef<HTMLHeadingElement>(null);
  /** Bumped on every local change; a background refresh that started earlier is dropped. */
  const changeSeq = useRef(0);
  const busyRef = useRef(false);
  useEffect(() => {
    busyRef.current = busy;
    if (busy) changeSeq.current += 1;
  }, [busy]);

  function syncPricingForm(inv: Invoice) {
    const dt = (inv.discount_type as PricingType) || "none";
    const st = (inv.service_charge_type as PricingType) || "none";
    setDiscType(dt);
    setDiscValue(
      dt === "none" ? "" : String(inv.discount_value ?? "").replace(/\.00$/, ""),
    );
    setDiscReason(inv.discount_reason || "");
    setScType(st);
    setScValue(
      st === "none"
        ? ""
        : String(inv.service_charge_value ?? "").replace(/\.00$/, ""),
    );
  }

  const load = useCallback(async () => {
    if (!orderId) return;
    try {
      const [o, items, cats, prefs, notes] = await Promise.all([
        api<Order>(`/orders/${orderId}/`),
        api<MenuItem[]>("/catalog/items/"),
        api<CatalogCategory[]>("/catalog/categories/").catch(
          () => [] as CatalogCategory[],
        ),
        // Shop prefs (any staff may read): waiters_can_bill + packing_charge_enabled.
        // A hiccup keeps what we had (first load: waiters may bill, no packing).
        api<{ waiters_can_bill?: boolean; packing_charge_enabled?: boolean }>("/tenant/settings/").catch(
          () => null,
        ),
        // Older API (404) or a hiccup → fall back to the cached presets below.
        api<KitchenNote[]>("/catalog/kitchen-notes/").catch(() => null),
      ]);
      if (prefs) {
        setWaitersCanBill(prefs.waiters_can_bill !== false);
        setPackingOn(shopChargesPacking(prefs));
      }
      setOrder(o);
      setMenu(items.filter((i) => i));
      setCategories(
        [...cats].sort(
          (a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0),
        ),
      );
      const unbilled = o.lines.filter(
        (l) => l.status !== "void" && !lineHasInvoice(l),
      );
      // Do not auto-check all lines — staff picks seat/items on purpose
      setSelectedIds(new Set());
      if (o.invoice) {
        const inv = await api<Invoice>(`/billing/invoices/${o.invoice}/`);
        if (inv.status === "open") {
          setInvoice(inv);
          setPayAmount(inv.amount_due ?? inv.total);
          syncPricingForm(inv);
          setNote(
            unbilled.length > 0
              ? `Open bill — pay & close, then bill remaining ${unbilled.length} item(s)`
              : "Open bill — pay & close to finish",
          );
        } else if (unbilled.length === 0) {
          setInvoice(inv);
          setPayAmount("0.00");
        } else {
          setInvoice(null);
          setPayAmount("");
          setSelectedIds(new Set(unbilled.map((l) => l.id)));
          setNote(
            `${unbilled.length} item(s) still unbilled — select seat/items and bill`,
          );
        }
      } else {
        setInvoice(null);
        setPayAmount("");
      }
      const cached = await loadCache();
      const presets = Array.isArray(notes) ? notes : undefined;
      await saveCache(items, cached?.floor || [], presets);
      setKitchenNotes(presets ?? cached?.kitchen_notes ?? null);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      const cached = await loadCache();
      if (cached?.menu_items?.length) {
        setMenu(cached.menu_items);
        setKitchenNotes((prev) => prev ?? cached.kitchen_notes);
        setError("Offline — menu from cache; ticket needs reconnect to refresh");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [orderId, router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/pos/login");
      return;
    }
    if (!orderId) {
      router.replace("/pos/floor");
      return;
    }
    void load();
  }, [load, orderId, router, session.ready, session.token]);

  /**
   * Background refresh (every 15 s while visible, at once when the tab comes back):
   * picks up kitchen status changes and edits from other devices without resetting what
   * the cashier is doing — selection is kept (minus lines that are gone or billed), and
   * the bill form is left alone. Skipped while busy/offline; a result that raced with a
   * local change is dropped.
   */
  const softRefresh = useCallback(async () => {
    if (!orderId || busyRef.current || !isOnline()) return;
    const seq = changeSeq.current;
    try {
      const o = await api<Order>(`/orders/${orderId}/`);
      if (seq !== changeSeq.current || busyRef.current) return;
      setOrder(o);
      setSelectedIds((prev) => {
        if (prev.size === 0) return prev;
        const keep = new Set(
          o.lines.filter((l) => l.status !== "void" && !lineHasInvoice(l)).map((l) => l.id),
        );
        const next = new Set([...prev].filter((id) => keep.has(id)));
        return next.size === prev.size ? prev : next;
      });
    } catch {
      /* the next poll retries; offline banner explains */
    }
  }, [orderId]);

  usePolling(softRefresh, {
    intervalMs: TICKET_POLL_MS,
    enabled: session.ready && !!session.token && !!order && !isOrderMerged(order.status),
    immediate: false,
  });

  useEffect(() => {
    function onResolved(ev: Event) {
      const detail = (ev as CustomEvent<InvoiceResolved>).detail;
      if (!detail) return;
      if (detail.orderId && detail.orderId !== orderId) return;
      setInvoice((prev) => {
        if (!prev || prev.id !== detail.provisionalId) return prev;
        return { ...prev, id: detail.invoiceId, number: prev.number === "OFFLINE" ? "…" : prev.number };
      });
      void refreshInvoiceRef.current(detail.invoiceId)
        .then((inv) => {
          setNote(`Bill synced — ${displayBillNumber(inv.number)}`);
        })
        .catch(() => {
          /* still offline after path rewrite */
        });
      void load();
    }
    window.addEventListener(INVOICE_RESOLVED_EVENT, onResolved);
    return () => window.removeEventListener(INVOICE_RESOLVED_EVENT, onResolved);
  }, [load, orderId]);

  // Tenant currency (never a hardcoded symbol): bill first, then the menu.
  const currency = invoice?.currency_code || menu[0]?.currency_code || "INR";
  const money = useCallback((v: string | number | null | undefined) => formatCurrency(v, currency), [currency]);

  // Nets: item discounts and complimentary lines already taken off (line-discounts.md).
  const ticketTotals = useMemo(() => adjustmentTotals(order?.lines ?? []), [order]);
  // Packing preview on a parcel ticket (packing-charge.md); a bill shows its own amount.
  const parcel = !!order && isParcelOrder(order);
  const ticketPacking = useMemo(
    () => previewTicketPacking(order?.lines ?? [], menu, { parcel, enabled: packingOn }),
    [order, menu, parcel, packingOn],
  );
  const lineTotal = addMoney(ticketTotals.net, ticketPacking);

  const pendingCount = useMemo(
    () => order?.lines.filter((l) => l.status === "pending").length ?? 0,
    [order],
  );

  // Partial bills OK; ticket done only when order fully billed + last invoice closed (or cancelled).
  const cancelled = order?.status === "cancelled";
  // Merged = its lines live on another ticket now. Closed = billed, cancelled or merged.
  const merged = isOrderMerged(order?.status);
  const closed = isOrderClosed(order?.status);
  const invoiceOpen = invoice?.status === "open";
  const unbilledLines = useMemo(
    () => (order?.lines || []).filter((l) => l.status !== "void" && !lineHasInvoice(l)),
    [order],
  );
  const canSendKitchen = !noKitchen && !!order && !closed && pendingCount > 0;
  const canAdd = !!order && !closed;
  // New bill only when no open invoice (finish pay first)
  const roleCanBill =
    session.user?.role !== "waiter" || waitersCanBill;
  const canBillSelection =
    !noTables &&
    !!order &&
    !cancelled &&
    !merged &&
    !invoiceOpen &&
    unbilledLines.length > 0 &&
    selectedIds.size > 0 &&
    roleCanBill;
  const canBillAll =
    !!order &&
    !cancelled &&
    !merged &&
    !invoiceOpen &&
    unbilledLines.length > 0 &&
    roleCanBill;
  const canPay = !!invoice && invoiceOpen && !cancelled && !merged && roleCanBill;
  const canCancel =
    !!order &&
    !closed &&
    !(order.lines || []).some((l) => lineHasInvoice(l));
  // Shift / merge / move lines: active orders only; the API refuses the rest with a message.
  const canMove = !noTables && !!order && isOrderActive(order.status);
  // Discount / NC: unbilled lines or lines on the open (synced) bill; never a closed bill.
  const openInvoiceId = invoiceOpen && invoice && invoice.number !== "OFFLINE" ? invoice.id : null;
  const canDiscountLine = (line: Order["lines"][number]) =>
    !!order && roleCanBill && canAdjustLine(line, { orderActive: isOrderActive(order.status), openInvoiceId });
  const discountLine =
    discountLineId && order ? order.lines.find((l) => l.id === discountLineId && canDiscountLine(l)) ?? null : null;
  // Kept open if a refresh fires the line meanwhile: the server then says why it can't change.
  const noteLine = noteLineId && order && !closed ? order.lines.find((l) => l.id === noteLineId) ?? null : null;
  const isTakeaway = !!order && !order.table;
  const seatLabel = order?.table_label || (isTakeaway ? "Takeaway" : "Ticket");
  // A shop without tables came here from Quick bill ("Open as ticket"), so that is the way back.
  const backToCounter = noTables && roleCanBill;
  const backHref = backToCounter ? "/pos/counter" : "/pos/floor";
  const seatOptions = useMemo(() => {
    const capacity = Math.max(0, Math.min(Number(order?.table_capacity) || 0, 26));
    const letters = Array.from({ length: capacity }, (_, i) =>
      String.fromCharCode(65 + i),
    );
    // Keep seats already used on lines if capacity was lowered later.
    for (const line of order?.lines ?? []) {
      const s = (line.seat || "").trim();
      if (s && !letters.includes(s)) letters.push(s);
    }
    return ["", ...letters];
  }, [order?.table_capacity, order?.lines]);

  useEffect(() => {
    if (seatPick && !seatOptions.includes(seatPick)) {
      setSeatPick("");
    }
  }, [seatOptions, seatPick]);

  function resetAddSheet() {
    setPickItem(null);
    setPickQtys({});
  }

  function closeAddSheet() {
    if (busy) return;
    resetAddSheet();
  }

  function setVariantQty(key: string, next: number) {
    const qty = Math.max(0, Math.min(99, Math.floor(next)));
    setPickQtys((prev) => ({ ...prev, [key]: qty }));
  }

  async function confirmAdd(modifierOptionIds: string[] = [], kitchenNote = "") {
    if (!pickItem || !order) return;
    const item = pickItem;

    type Entry = { variant: MenuVariant | null; qty: number; label: string };
    const entries: Entry[] = [];

    if (item.variants.length > 1) {
      for (const v of item.variants) {
        const qty = pickQtys[v.id] ?? 0;
        if (qty > 0) {
          entries.push({
            variant: v,
            qty,
            label: `${qty}× ${v.name}`,
          });
        }
      }
      if (entries.length === 0) {
        setError("Set quantity on at least one size");
        return;
      }
    } else {
      const qty = Math.max(1, pickQtys._ ?? 1);
      const variant = item.variants[0] ?? null;
      entries.push({
        variant,
        qty,
        label: `${qty}× ${item.name}`,
      });
    }

    setBusy(true);
    setError(null);
    try {
      let queued = false;
      // Use latest order id for path; body always uses same order.id
      for (const entry of entries) {
        const result = await mutateOrQueue<Order>({
          path: `/orders/${order.id}/lines/`,
          method: "POST",
          body: {
            menu_item_id: item.id,
            variant_id: entry.variant?.id ?? null,
            quantity: String(entry.qty),
            seat: seatPick,
            // Same modifiers and note on every size added from this sheet (modifiers.md,
            // kitchen-notes.md § POS UI); the note only when there is one.
            ...(modifierOptionIds.length ? { modifier_option_ids: modifierOptionIds } : {}),
            ...(kitchenNote ? { kitchen_note: kitchenNote } : {}),
          },
          kind: "order.add_line",
        });
        if ("queued" in result && result.queued) {
          queued = true;
          continue;
        }
        setOrder(result.data);
      }
      setSelectedIds(new Set());
      if (queued) {
        setNote("Offline — line(s) queued. Syncs when online.");
      } else {
        setNote(`Added ${entries.map((e) => e.label).join(", ")}`);
      }
      resetAddSheet();
    } catch (err) {
      markUnavailableFrom(err);
      setError(err instanceof ApiError ? err.message : "Add failed");
    } finally {
      setBusy(false);
    }
  }

  async function changeLineQty(lineId: string, nextQty: number) {
    if (!order) return;
    const qty = Math.max(1, Math.min(99, Math.floor(nextQty)));
    const line = order.lines.find((l) => l.id === lineId);
    if (line && line.status !== "pending" && qty < Number(line.quantity)) {
      // Fired line: server needs a reason + manager PIN (void_line) — ask first.
      // Never queue it offline: the approval can't be replayed, the sync would be refused.
      if (!isOnline()) {
        setError(OFFLINE_FIRED_CUT_MESSAGE);
        return;
      }
      setError(null);
      setQtyCut({ id: lineId, name: line.name_snapshot, from: Number(line.quantity), to: qty });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await mutateOrQueue<Order>({
        path: `/orders/lines/${lineId}/quantity/`,
        method: "POST",
        body: { quantity: String(qty) },
        kind: "order.set_line_quantity",
        scope: orderId,
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — qty change queued. Syncs when online.");
        setOrder((prev) => {
          if (!prev) return prev;
          return {
            ...prev,
            lines: prev.lines.map((l) =>
              l.id === lineId ? { ...l, quantity: String(qty) } : l,
            ),
          };
        });
        return;
      }
      setOrder(result.data);
      setNote(null);
    } catch (err) {
      markUnavailableFrom(err);
      setError(err instanceof ApiError ? err.message : "Qty update failed");
    } finally {
      setBusy(false);
    }
  }

  async function confirmQtyCut(reason: string) {
    if (!qtyCut) return;
    const target = qtyCut;
    setBusy(true);
    setError(null);
    try {
      // Online only: a queued replay could not carry the manager approval.
      const o = await withManagerApproval(
        "void_line",
        (headers) =>
          api<Order>(`/orders/lines/${target.id}/quantity/`, {
            method: "POST",
            body: { quantity: String(target.to), reason },
            headers,
          }),
        {
          objectType: "OrderLine",
          objectId: target.id,
          description: `Reduce ${target.name} ${target.from} → ${target.to} · ${reason}`,
        },
      );
      setOrder(o);
      setQtyCut(null);
      setNote(`Reduced ${target.name} to ${target.to}`);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      if (isNetworkError(err)) {
        setQtyCut(null);
        setError(OFFLINE_FIRED_CUT_MESSAGE);
        return;
      }
      setError(err instanceof ApiError ? err.message : "Qty update failed");
    } finally {
      setBusy(false);
    }
  }

  /** Server says not available / removed (item-availability.md): grey the tile instead of waiting for a reload. */
  function markUnavailableFrom(err: unknown) {
    const id = unavailableItemId(err);
    if (id) setMenu((prev) => applyAvailability(prev, [id], false));
  }

  function onTapAdd(item: MenuItem) {
    if (!canAdd || busy || isUnavailable(item)) return;
    setError(null);
    setPickItem(item);
    if (item.variants.length > 1) {
      // Each size starts at 0 — set Half=4 without touching Full
      const next: Record<string, number> = {};
      for (const v of item.variants) next[v.id] = 0;
      setPickQtys(next);
    } else {
      setPickQtys({ _: 1 });
    }
  }

  function priceHint(item: MenuItem): string {
    if (item.variants.length === 0) return money(item.base_price);
    if (item.variants.length === 1) {
      return `${money(item.variants[0].price)} · ${item.variants[0].name}`;
    }
    const prices = item.variants.map((v) => Number(v.price));
    const lo = Math.min(...prices);
    const hi = Math.max(...prices);
    return lo === hi ? money(lo) : `${money(lo)}–${money(hi)}`;
  }

  async function sendKitchen() {
    if (!order) return;
    setBusy(true);
    setError(null);
    try {
      const result = await mutateOrQueue<Order>({
        path: `/orders/${order.id}/send-kitchen/`,
        method: "POST",
        body: {},
        kind: "order.send_kitchen",
      });
      if ("queued" in result && result.queued) {
        // Treat the lines as fired locally: a later qty cut must take the manager-PIN
        // path (blocked offline) instead of queueing a decrease the server will refuse.
        setOrder((prev) =>
          prev
            ? {
                ...prev,
                lines: prev.lines.map((l) => (l.status === "pending" ? { ...l, status: "preparing" } : l)),
              }
            : prev,
        );
        setNote("Offline — send-kitchen queued.");
        return;
      }
      setOrder(result.data);
      setKotSends((n) => n + 1);
      setNote(
        order.status === "open"
          ? "Sent to kitchen"
          : `Fired ${pendingCount} new line(s) to kitchen`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Send failed");
    } finally {
      setBusy(false);
    }
  }

  function cancelTicket() {
    if (!order) return;
    setCancelSheetOpen(true);
  }

  async function openMoveSheet() {
    if (!order || busy) return;
    // Online only: a move decided offline could land on a table someone has since opened.
    if (!isOnline()) {
      setError(TABLE_MOVES_OFFLINE_MESSAGE);
      return;
    }
    // Queued changes for this ticket replay against the old order; let them land first.
    const waiting = outboxJobsForOrder(await listOutboxJobs().catch(() => []), order);
    if (waiting.length > 0) {
      setError(pendingSyncMessage(waiting.length));
      return;
    }
    setError(null);
    setMoveOpen(true);
  }

  function onTableMoveDone(outcome: TableMoveOutcome) {
    changeSeq.current += 1; // drop any background refresh that started before the move
    setMoveOpen(false);
    setError(null);
    if (outcome.kind === "move_lines") {
      if (outcome.navigateTo) {
        // Every item left: this ticket is now merged into the target — continue there.
        router.push(outcome.navigateTo);
        return;
      }
      setOrder(outcome.from);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        for (const id of outcome.movedLineIds) next.delete(id);
        return next;
      });
      setNote(outcome.message);
      return;
    }
    // Shift / merge: the API returns this order, refreshed (new label, merged lines).
    setOrder(outcome.order);
    setSelectedIds(new Set());
    setNote(outcome.message);
  }

  async function confirmCancelTicket(reason: string) {
    if (!order) return;
    setBusy(true);
    setError(null);
    try {
      // Fired orders need a manager PIN (manager-approval.md).
      await withManagerApproval(
        "cancel_order",
        (headers) =>
          api<Order>(`/orders/${order.id}/cancel/`, { method: "POST", body: { reason }, headers }),
        { objectType: "Order", objectId: order.id, description: `Cancel ${order.number} · ${reason}` },
      );
      setCancelSheetOpen(false);
      setNote("Order cancelled");
      window.setTimeout(() => router.push("/pos/floor"), 700);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(err instanceof ApiError ? err.message : "Cancel failed");
    } finally {
      setBusy(false);
    }
  }

  async function refreshInvoice(invoiceId: string) {
    const inv = await api<Invoice>(`/billing/invoices/${invoiceId}/`);
    setInvoice(inv);
    setPayAmount(inv.amount_due ?? "0.00");
    if (inv.status === "open") syncPricingForm(inv);
    return inv;
  }
  // Latest-function ref for the window event listener above (no re-subscribe per render).
  const refreshInvoiceRef = useRef(refreshInvoice);
  useEffect(() => {
    refreshInvoiceRef.current = refreshInvoice;
  });

  async function applyPricing() {
    if (!invoice || invoice.status !== "open") return;
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string> = {
        discount_type: discType,
        discount_reason: discReason.trim(),
        service_charge_type: scType,
      };
      if (discType !== "none") {
        body.discount_value = discValue.trim() || "0";
      }
      if (scType !== "none") {
        body.service_charge_value = scValue.trim() || "0";
      }
      // Adding/increasing a discount needs a manager PIN; removing does not. Lowering the
      // service charge on a printed bill needs one too: the 403 names that action and the
      // keypad asks for it instead (approvalForRetry).
      const inv = await withManagerApproval(
        "discount",
        (headers) =>
          api<Invoice>(`/billing/invoices/${invoice.id}/pricing/`, { method: "POST", body, headers }),
        {
          // Token covers this bill and the configured value (discounts.md).
          objectType: "Invoice",
          objectId: invoice.id,
          amount: discType !== "none" ? discValue.trim() || "0" : undefined,
          amountUnit: discType === "percent" ? "percent" : "money",
          description: `Discount ${discType === "percent" ? `${discValue.trim()}%` : discType === "fixed" ? formatCurrency(discValue.trim() || "0", invoice.currency_code || currency) : ""} on ${isProvisionalNumber(invoice.number) ? "open bill" : invoice.number}${discReason.trim() ? ` · ${discReason.trim()}` : ""}`,
        },
      );
      setInvoice(inv);
      setPayAmount(inv.amount_due ?? inv.total);
      syncPricingForm(inv);
      setNote(`Pricing updated — due ${formatCurrency(inv.amount_due ?? inv.total, inv.currency_code || currency)}`);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(err instanceof ApiError ? err.message : "Pricing update failed");
    } finally {
      setBusy(false);
    }
  }

  async function billLines(body: { line_ids?: string[]; seat?: string }) {
    if (!order) throw new Error("No order");

    const pickLines = () => {
      let lines = order.lines.filter(
        (l) => l.status !== "void" && !lineHasInvoice(l),
      );
      if (body.line_ids) {
        const set = new Set(body.line_ids);
        lines = lines.filter((l) => set.has(l.id));
      }
      if ("seat" in body) {
        const seat = (body.seat || "").trim();
        lines = lines.filter((l) => (l.seat || "") === seat);
      }
      return lines;
    };

    const client_uuid = newClientUuid();
    const result = await mutateOrQueue<Order>({
      path: `/orders/${order.id}/bill/`,
      method: "POST",
      body: { ...body, client_uuid },
      kind: "order.bill",
      client_uuid,
    });

    if ("queued" in result && result.queued) {
      const lines = pickLines();
      if (lines.length === 0) throw new Error("No billable lines");
      const subtotal = lines.reduce(
        (s, l) => s + Number(l.quantity) * Number(l.unit_price),
        0,
      );
      // Parcel packing on these lines, taxed with the food (packing-charge.md).
      const packingApplied = isParcelOrder(order) && packingOn;
      const packing = previewTicketPacking(lines, menu, { parcel: packingApplied, enabled: packingOn });
      const taxable = subtotal + Number(packing);
      // Offline ESTIMATE only (default 5%, rupee-rounded like the server); the real GST
      // bill replaces it as soon as the queued order.bill syncs.
      const tax = Math.round(taxable * 0.05 * 100) / 100;
      const exact = Math.round((taxable + tax) * 100) / 100;
      const total = Math.round(exact);
      const provisional: Invoice = {
        id: client_uuid,
        number: "OFFLINE",
        status: "open",
        subtotal: subtotal.toFixed(2),
        taxable_value: taxable.toFixed(2),
        packing_applied: packingApplied,
        packing_charge_amount: packing,
        tax_amount: tax.toFixed(2),
        total: total.toFixed(2),
        round_off: (total - exact).toFixed(2),
        amount_paid: "0.00",
        amount_due: total.toFixed(2),
        payments: [],
      };
      setOrder({
        ...order,
        invoice: client_uuid,
        lines: order.lines.map((l) =>
          lines.some((x) => x.id === l.id) ? { ...l, invoice: client_uuid } : l,
        ),
      });
      setSelectedIds(new Set());
      setInvoice(provisional);
      setPayAmount(provisional.amount_due ?? provisional.total);
      return provisional;
    }

    setOrder(result.data);
    setSelectedIds(new Set());
    if (!result.data.invoice) throw new Error("No invoice on order");
    return refreshInvoice(result.data.invoice);
  }

  async function openBillSelected() {
    if (!order || selectedIds.size === 0) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const inv = await billLines({ line_ids: Array.from(selectedIds) });
      setNote(
        inv.number === "OFFLINE"
          ? "Offline bill (estimate) — pay/close queues until sync"
          : "Bill open — add payments, then close",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  async function openBillSeat(seat: string) {
    if (!order) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const inv = await billLines({ seat });
      setNote(
        inv.number === "OFFLINE"
          ? `Offline bill for seat ${seat || "—"} — syncs when online`
          : `Bill open for seat ${seat || "—"}`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  async function openBillAll() {
    if (!order) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const inv = await billLines({});
      setNote(
        inv.number === "OFFLINE"
          ? "Offline full bill (estimate) — pay/close queues until sync"
          : "Full bill open — add payments, then close",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  async function addPayment() {
    if (!order) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      if (!invoice) throw new Error("Open a bill first");
      const due = Number(invoice.amount_due ?? invoice.total);
      const amount = payAmount.trim() ? Number(payAmount) : due;
      if (!(amount > 0) || amount > due + 1e-9) {
        throw new Error(`Enter amount between 0.01 and ${due.toFixed(2)}`);
      }
      // Same key on retry of this attempt → server never records it twice.
      const payKey = paymentAttemptKey(invoice.id, payMethod, amount.toFixed(2));
      const result = await mutateOrQueue({
        path: `/billing/invoices/${invoice.id}/payments/`,
        method: "POST",
        body: {
          method: payMethod,
          amount: amount.toFixed(2),
          reference: payMethod === "upi" ? upiRef.trim() : "",
          idempotency_key: payKey,
        },
        kind: "billing.pay",
        client_uuid: payKey,
      });
      settlePaymentAttempt(invoice.id, payMethod, amount.toFixed(2));
      if ("queued" in result && result.queued) {
        setNote("Offline — payment queued. Syncs when online.");
        return;
      }
      const next = await refreshInvoice(invoice.id);
      const left = Number(next.amount_due ?? 0);
      setNote(
        left <= 0
          ? "Fully paid — tap Close bill"
          : `Paid · due ${money(left)}`,
      );
    } catch (err) {
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        if (invoice) void refreshInvoice(invoice.id).catch(() => undefined);
        return;
      }
      setError(err instanceof ApiError ? err.message : "Payment failed");
    } finally {
      setBusy(false);
    }
  }

  async function afterInvoiceClosed(closedInvoiceId: string) {
    const o = await api<Order>(`/orders/${orderId}/`);
    setOrder(o);
    const still = o.lines.some(
      (l) => l.status !== "void" && !lineHasInvoice(l),
    );
    if (still) {
      const left = o.lines.filter(
        (l) => l.status !== "void" && !lineHasInvoice(l),
      );
      setInvoice(null);
      setPayAmount("");
      setSelectedIds(new Set(left.map((l) => l.id)));
      setNote(
        noTables
          ? `Paid bill closed. ${left.length} item(s) left — Bill (F4), then pay.`
          : `Paid bill closed. ${left.length} item(s) left — Bill selected / Bill seat, then pay.`,
      );
      return;
    }
    // Replace: the ticket is finished, so the receipt's Back goes to the floor, not to it.
    router.replace(`/pos/receipt/${closedInvoiceId}`);
  }

  async function closeBill() {
    if (!invoice) return;
    setBusy(true);
    setError(null);
    try {
      const result = await mutateOrQueue({
        path: `/billing/invoices/${invoice.id}/close/`,
        method: "POST",
        body: {},
        kind: "billing.close",
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — close bill queued. Syncs when online.");
        return;
      }
      await afterInvoiceClosed(invoice.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Close failed");
    } finally {
      setBusy(false);
    }
  }

  async function payRemainingAndClose() {
    if (!order || !invoice) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const due = Number(invoice.amount_due ?? invoice.total);
      if (due > 0) {
        const payKey = paymentAttemptKey(invoice.id, payMethod, due.toFixed(2));
        const pay = await mutateOrQueue({
          path: `/billing/invoices/${invoice.id}/payments/`,
          method: "POST",
          body: {
            method: payMethod,
            amount: due.toFixed(2),
            reference: payMethod === "upi" ? upiRef.trim() : "",
            idempotency_key: payKey,
          },
          kind: "billing.pay",
          client_uuid: payKey,
        });
        settlePaymentAttempt(invoice.id, payMethod, due.toFixed(2));
        if ("queued" in pay && pay.queued) {
          const closeQ = await mutateOrQueue({
            path: `/billing/invoices/${invoice.id}/close/`,
            method: "POST",
            body: {},
            kind: "billing.close",
          });
          setNote(
            "queued" in closeQ && closeQ.queued
              ? "Offline — pay + close queued. Syncs when online."
              : "Offline — payment queued.",
          );
          return;
        }
      }
      const close = await mutateOrQueue({
        path: `/billing/invoices/${invoice.id}/close/`,
        method: "POST",
        body: {},
        kind: "billing.close",
      });
      if ("queued" in close && close.queued) {
        setNote("Offline — close bill queued. Syncs when online.");
        return;
      }
      await afterInvoiceClosed(invoice.id);
    } catch (err) {
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        return;
      }
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  function toggleLine(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function openVoidSheet(lineId: string, name: string) {
    const line = order?.lines.find((l) => l.id === lineId);
    // Voiding a fired line needs a manager PIN → online only (never queued).
    if (line && line.status !== "pending" && !isOnline()) {
      setError(OFFLINE_FIRED_CUT_MESSAGE);
      return;
    }
    setError(null);
    setVoidTarget({ id: lineId, name });
  }

  function openDiscountSheet(lineId: string) {
    // Approval can't be queued, so discounts are online only (never the outbox).
    if (!isOnline()) {
      setError(LINE_DISCOUNT_OFFLINE_MESSAGE);
      return;
    }
    setError(null);
    setDiscountLineId(lineId);
  }

  function onKitchenNoteDone(saved: KitchenNoteSaved) {
    changeSeq.current += 1; // drop a background refresh that started before the change
    setNoteLineId(null);
    if (saved.kind === "saved") setOrder(saved.order);
    else setOrder((prev) => (prev ? withLineKitchenNote(prev, saved.lineId, saved.kitchenNote) : prev));
    setNote(saved.message);
  }

  async function onLineDiscountDone(o: Order, message: string) {
    changeSeq.current += 1; // drop a background refresh that started before the change
    const lineId = discountLineId;
    setDiscountLineId(null);
    setOrder(o);
    setNote(message);
    const changed = o.lines.find((l) => l.id === lineId);
    // A line on the open bill changes the bill too: refetch it (same as after pricing).
    if (invoice && changed?.invoice && changed.invoice === invoice.id) {
      try {
        await refreshInvoice(invoice.id);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Bill total could not refresh — reopen the ticket");
      }
    }
  }

  async function onBillNoChargeDone() {
    if (!invoice) return;
    changeSeq.current += 1;
    try {
      const [o, inv] = await Promise.all([api<Order>(`/orders/${orderId}/`), refreshInvoice(invoice.id)]);
      setOrder(o);
      setNote(
        Number(inv.amount_due ?? inv.total) <= 0
          ? "Bill is complimentary — tap Close bill (no payment needed)"
          : `Bill updated — due ${formatCurrency(inv.amount_due ?? inv.total, inv.currency_code || currency)}`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill could not refresh — reopen the ticket");
    }
  }

  /** Parcel chip, no-bill path: flip locally first (the outbox replays it if offline). */
  function setParcelLocal(isParcel: boolean) {
    changeSeq.current += 1; // drop a background refresh that started before the change
    setOrder((prev) => (prev ? { ...prev, is_parcel: isParcel } : prev));
  }

  async function onParcelSaved(outcome: ParcelOutcome) {
    changeSeq.current += 1;
    if (outcome.kind === "queued") {
      setNote(parcelMessage(outcome.isParcel, packingOn, true));
      return;
    }
    setOrder(outcome.order);
    if (!outcome.invoiceId) {
      setNote(parcelMessage(outcome.isParcel, packingOn));
      return;
    }
    // The open bill was recalculated on the server (packing on / off): refetch it.
    try {
      const inv = await refreshInvoice(outcome.invoiceId);
      setNote(
        `${parcelMessage(outcome.isParcel, packingOn)} — due ${formatCurrency(inv.amount_due ?? inv.total, inv.currency_code || currency)}`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill total could not refresh — reopen the ticket");
    }
  }

  function closeVoidSheet() {
    if (busy) return;
    setVoidTarget(null);
  }

  async function confirmVoid(reasonInput: string) {
    if (!voidTarget) return;
    const reason = reasonInput.trim();
    if (reason.length < 3) {
      setError("Void reason required (min 3 characters)");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      // Lines already sent to kitchen need a manager PIN.
      const o = await withManagerApproval(
        "void_line",
        (headers) =>
          api<Order>(`/orders/lines/${voidTarget.id}/void/`, { method: "POST", body: { reason }, headers }),
        {
          objectType: "OrderLine",
          objectId: voidTarget.id,
          description: `Void ${voidTarget.name} · ${reason}`,
        },
      );
      setOrder(o);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        next.delete(voidTarget.id);
        return next;
      });
      setNote(`Voided: ${voidTarget.name}`);
      setVoidTarget(null);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      if (isNetworkError(err)) {
        const fired = order?.lines.some((l) => l.id === voidTarget.id && l.status !== "pending");
        setVoidTarget(null);
        setError(fired ? OFFLINE_FIRED_CUT_MESSAGE : "You're offline — voiding needs a connection. Reconnect and try again.");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Void failed");
    } finally {
      setBusy(false);
    }
  }

  async function discardOpenBill(): Promise<boolean> {
    if (!invoice || invoice.status !== "open") return true;
    const paid = Number(invoice.amount_paid ?? 0);
    if (paid > 0) {
      setError(
        "This bill has payments — finish Pay due · close (cannot discard).",
      );
      return false;
    }
    setBusy(true);
    setError(null);
    try {
      const invoiceId = invoice.id;
      // An open bill has no fiscal number yet (assigned at close), so discarding it leaves no
      // gap. A printed one (the guest has it) needs a manager PIN unless the shop turned that
      // off (manager-approval.md § Shop setting); the server decides and audits every discard.
      await withManagerApproval(
        "discard_invoice",
        (headers) => api(`/billing/invoices/${invoiceId}/discard/`, { method: "POST", body: {}, headers }),
        {
          objectType: "Invoice",
          objectId: invoiceId,
          title: "Discard a printed bill",
          description: `The guest has this bill · ${formatCurrency(invoice.total, invoice.currency_code || currency)}`,
        },
      );
      await load();
      setNote(noTables ? "Open bill discarded — change items and bill again." : "Open bill discarded — pick seats/items again.");
      return true;
    } catch (err) {
      if (isApprovalCancelled(err)) return false;
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        return false;
      }
      setError(err instanceof ApiError ? err.message : "Discard failed");
      return false;
    } finally {
      setBusy(false);
    }
  }

  /**
   * Leaving with the bill open (a tab in the top bar, a chip in the bill strip, the name menu's
   * Account): ask first, as Back did. The tap is held and replayed once the guest's bill is
   * settled with them — kept open (paid / printed) or discarded.
   */
  function guardLeave(e: React.MouseEvent) {
    if (leaveReplay.current || !invoiceOpen || !invoice) return;
    const target = (e.target as HTMLElement).closest<HTMLElement>("a[href], button[data-leaves]");
    if (!target || target.getAttribute("aria-current") === "true" || target.getAttribute("target") === "_blank") return;
    e.preventDefault();
    e.stopPropagation();
    leaveClick.current = target;
    setLeavePrompt(
      Number(invoice.amount_paid ?? 0) > 0 ? "paid" : invoice.pre_bill_printed_at ? "printed" : "discard",
    );
  }

  async function confirmLeave() {
    const kind = leavePrompt;
    if (kind !== "paid" && kind !== "printed") {
      const discarded = await discardOpenBill();
      if (!discarded) {
        setLeavePrompt(null);
        return;
      }
    }
    setLeavePrompt(null);
    const target = leaveClick.current;
    leaveClick.current = null;
    if (target?.isConnected) {
      leaveReplay.current = true;
      try {
        target.click();
      } finally {
        leaveReplay.current = false;
      }
      return;
    }
    router.push(backHref);
  }

  const amountDue = Number(invoice?.amount_due ?? invoice?.total ?? 0);
  const amountPaid = Number(invoice?.amount_paid ?? 0);
  const canCloseBill = canPay && amountDue <= 0;
  const seatsOnTicket = useMemo(() => {
    const s = new Set<string>();
    for (const l of unbilledLines) {
      if (l.seat) s.add(l.seat);
    }
    return Array.from(s).sort();
  }, [unbilledLines]);

  /** Quick bill's chip list: categories in admin order that have items on the menu. */
  const categoryChips = useMemo(() => {
    if (categories.length > 0) {
      const used = new Set(menu.map((m) => m.category_name));
      return categories.map((c) => c.name).filter((n) => used.has(n));
    }
    return Array.from(new Set(menu.map((m) => m.category_name).filter(Boolean))).sort();
  }, [categories, menu]);

  /** Rows instead of photo tiles when most dishes have no photo, as on Quick bill. */
  const listLook = useMemo(() => prefersMenuList(menu), [menu]);

  const filteredMenu = useMemo(() => {
    const q = menuQuery.trim().toLowerCase();
    return menu.filter((item) => {
      if (menuCategory !== "all" && item.category_name !== menuCategory) {
        return false;
      }
      if (q && !item.name.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [menu, menuCategory, menuQuery]);

  const sendLabel =
    order?.status === "open" || !order
      ? "Send kitchen"
      : `Fire new (${pendingCount})`;

  async function newTakeaway() {
    if (busy) return;
    if (invoiceOpen) {
      setError("Finish or discard the open bill on this ticket first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await mutateOrQueue<Order>({
        path: "/orders/",
        method: "POST",
        body: { table_label: "Takeaway" },
        kind: "order.create",
        open_after_sync: true,
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — takeaway queued. It opens from the floor when synced.");
        return;
      }
      router.push(`/pos/ticket/${result.data.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start takeaway");
    } finally {
      setBusy(false);
    }
  }

  /** The bill action F4 / the dock would run right now, if any. */
  function billShortcut() {
    if (canBillSelection) void openBillSelected();
    else if (canBillAll) void openBillAll();
    else if (!roleCanBill) setError("Waiters cannot create bills in this shop. Ask a cashier or manager.");
    else if (invoiceOpen) setNote("A bill is already open — pay & close it first (F8).");
    else setNote("Nothing left to bill on this ticket.");
  }

  function payShortcut() {
    if (canCloseBill) void closeBill();
    else if (invoiceOpen && canPay) void payRemainingAndClose();
    else if (!invoice || !invoiceOpen) setNote("Open a bill first (F4).");
  }

  function sendShortcut() {
    if (canSendKitchen) void sendKitchen();
    else if (noKitchen) setNote("This shop has no kitchen screen or KOT printer — bill with F4.");
    else setNote(pendingCount === 0 ? "Nothing new to send to the kitchen." : "This ticket can't be sent now.");
  }

  useShortcuts(
    {
      [POS_KEYS.search]: () => {
        if (!canAdd) return;
        searchRef.current?.focus();
        searchRef.current?.select();
      },
      [POS_KEYS.help]: () => setHelpOpen(true),
      [POS_KEYS.helpAlt]: () => setHelpOpen(true),
      [POS_KEYS.sendKot]: () => !busy && sendShortcut(),
      [POS_KEYS.bill]: () => !busy && billShortcut(),
      [POS_KEYS.pay]: () => !busy && payShortcut(),
      [POS_KEYS.newTakeaway]: () => void newTakeaway(),
    },
    !!order,
  );

  /** One contextual primary action for the phone/portrait dock. */
  const dockAction: { label: string; run: () => void; disabled: boolean } | null = !order
    ? null
    : canSendKitchen
      ? { label: sendLabel, run: () => void sendKitchen(), disabled: busy }
      : invoiceOpen
        ? canCloseBill
          ? { label: "Close bill", run: () => void closeBill(), disabled: busy }
          : { label: "Pay due · close", run: () => void payRemainingAndClose(), disabled: busy || !canPay }
        : canBillAll
          ? {
              label: canBillSelection ? `Bill selected (${selectedIds.size})` : noTables ? "Bill" : "Bill all",
              run: billShortcut,
              disabled: busy,
            }
          : null;
  const activeLineCount = (order?.lines || []).filter((l) => l.status !== "void").length;

  // Stale tab on a merged order: read-only, with a link to the ticket that holds the items.
  if (order && merged) {
    return <MergedTicketView order={order} slug={session.ready ? session.slug || "—" : "…"} />;
  }

  return (
    <div className="app-shell app-shell--ticket">
      <OfflineBanner />
      <div className="pos-frame" onClickCapture={guardLeave}>
        <PosTopBar
          subtitle={isTakeaway ? seatLabel : `Table ${seatLabel}`}
          onHelp={() => setHelpOpen(true)}
          onNote={setNote}
          onError={setError}
        />
        <BillStrip active={orderId} onError={setError} onNote={setNote} />
      </div>
      <main className="main main--ticket">
        {error ? (
          <div
            className={`error${error === OFFLINE_FIRED_CUT_MESSAGE || error === TABLE_MOVES_OFFLINE_MESSAGE || error === LINE_DISCOUNT_OFFLINE_MESSAGE ? " offline-block" : ""}`}
            role="alert"
          >
            {error}
          </div>
        ) : null}
        {note ? (
          <div className="panel ticket-note" role="status" style={{ background: "#dff3ec", color: "var(--mint)" }}>
            {note}
          </div>
        ) : null}
        <KotPrintStatus orderId={orderId} refreshKey={kotSends} />
        {!order && !error ? (
          <div className="panel" role="status" style={{ marginBottom: "1rem" }}>
            Loading ticket…
          </div>
        ) : null}
        <div className="ticket-layout ticket-layout--browse">
          <section className="panel ticket-browse" aria-label="Menu">
            <div className="ticket-browse__toolbar">
              <label className="ticket-search">
                <span className="sr-only">Search menu</span>
                <input
                  ref={searchRef}
                  type="search"
                  placeholder="Search items…  ( / )"
                  value={menuQuery}
                  disabled={busy || !canAdd}
                  onChange={(e) => setMenuQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      const first = filteredMenu.find((m) => !isUnavailable(m));
                      if (first) onTapAdd(first);
                    } else if (e.key === "Escape" && menuQuery) {
                      e.preventDefault();
                      setMenuQuery("");
                    }
                  }}
                  aria-keyshortcuts="/"
                  autoComplete="off"
                />
              </label>
              {/* Takeaway / no-capacity tables only offer "No seat" — no picker to show. */}
              {seatOptions.length > 1 ? (
                <div className="pay-methods pay-methods--seats" role="group" aria-label="Seat for new items">
                  {seatOptions.map((s) => (
                    <button
                      key={s || "none"}
                      type="button"
                      className={`pay-chip${seatPick === s ? " is-active" : ""}`}
                      aria-pressed={seatPick === s}
                      disabled={busy || !canAdd}
                      onClick={() => setSeatPick(s)}
                    >
                      {s ? `Seat ${s}` : "No seat"}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
            {/* Quick bill's chips, tiles and list: switching Counter ↔ a table keeps the menu in place. */}
            <div className="quick-cats" role="group" aria-label="Menu categories">
              <button
                type="button"
                className={`quick-cat${menuCategory === "all" ? " is-active" : ""}`}
                aria-pressed={menuCategory === "all"}
                disabled={busy || !canAdd}
                onClick={() => setMenuCategory("all")}
              >
                All
              </button>
              {categoryChips.map((name) => (
                <button
                  key={name}
                  type="button"
                  className={`quick-cat${menuCategory === name ? " is-active" : ""}`}
                  aria-pressed={menuCategory === name}
                  disabled={busy || !canAdd}
                  onClick={() => setMenuCategory(name)}
                >
                  {name}
                </button>
              ))}
            </div>
            {menu.length === 0 && !error ? (
              <p className="muted" style={{ marginTop: "1rem" }} role="status">
                {order ? "No menu items yet. Add items in Admin → Menu." : "Loading menu…"}
              </p>
            ) : filteredMenu.length === 0 ? (
              <p className="muted" style={{ marginTop: "1rem" }}>
                No items match{menuQuery.trim() ? ` “${menuQuery.trim()}”` : ""}.
              </p>
            ) : listLook ? (
              <div className="quick-list">
                {(menuCategory === "all" && !menuQuery.trim()
                  ? groupMenuRows(filteredMenu, categoryChips)
                  : [{ name: "", items: filteredMenu }]
                ).map((group) => (
                  <section key={group.name || "_rows"} className="quick-list__group" aria-label={group.name || undefined}>
                    {group.name ? <h3 className="quick-list__head">{group.name}</h3> : null}
                    {group.items.map((item) => {
                      const unavailable = isUnavailable(item);
                      const choice = item.variants.length > 1 ? "Sizes" : item.modifier_groups?.length ? "Options" : null;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          className={`menu-row${unavailable ? " is-unavailable" : ""}`}
                          disabled={busy || !canAdd || unavailable}
                          onClick={() => onTapAdd(item)}
                        >
                          <span className="menu-row__name">{item.name}</span>
                          {unavailable ? (
                            <span className="menu-row__price menu-tile__unavailable">Not available</span>
                          ) : (
                            <span className="menu-row__price">
                              {compactPriceText(priceHint(item))}
                              {choice ? <span className="menu-row__tag">{choice}</span> : null}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </section>
                ))}
              </div>
            ) : (
              <div className="menu-grid quick-grid">
                {filteredMenu.map((item) => {
                  const unavailable = isUnavailable(item);
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`menu-tile${unavailable ? " is-unavailable" : ""}`}
                      disabled={busy || !canAdd || unavailable}
                      onClick={() => onTapAdd(item)}
                    >
                      {/* No letter placeholder: a dish with no photo (or a broken one) is just name + price. */}
                      <PosThumb className="menu-tile__img" src={item.image_url} fallback={null} />
                      <span className="menu-tile__name">{item.name}</span>
                      {unavailable ? (
                        <span className="menu-tile__meta menu-tile__unavailable">Not available</span>
                      ) : (
                        <span className="menu-tile__meta">
                          {compactPriceText(priceHint(item))}
                          {item.modifier_groups?.length ? <span className="menu-tile__tag">Options</span> : null}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          <section className="panel ticket-check" id="ticket-check" aria-labelledby="ticket-check-title">
            <div className="ticket-check__head">
              <div className="ticket-check__id">
                <h2 id="ticket-check-title" ref={checkHeadingRef} tabIndex={-1}>
                  {order?.number || "Ticket"}
                </h2>
                <TokenBadge order={order} />
              </div>
              {order && packingOn && isOrderActive(order.status) ? (
                <ParcelToggle
                  order={order}
                  openInvoice={invoiceOpen && invoice ? invoice : null}
                  disabled={busy}
                  blockedReason={invoiceOpen && !roleCanBill ? PARCEL_NO_BILLING_MESSAGE : null}
                  onOptimistic={setParcelLocal}
                  onBillPending={setBusy}
                  onSaved={onParcelSaved}
                />
              ) : null}
            </div>
            {noTables ? (
              // Counter: who took it and a plain "Open" say nothing; show only a real change.
              order && order.status !== "open" ? (
                <p className="muted ticket-check__status">
                  {seatLabel} · {ORDER_STATUS_LABEL[order.status] || order.status.replace(/_/g, " ")}
                </p>
              ) : null
            ) : (
              <p className="muted ticket-check__status">
                {order ? `${seatLabel} · ` : ""}
                Status: {order ? ORDER_STATUS_LABEL[order.status] || order.status.replace(/_/g, " ") : "…"}
                {waiterLabel(order?.taken_by) ? ` · ${waiterLabel(order?.taken_by)}` : ""}
              </p>
            )}
            {order && activeLineCount === 0 ? (
              <p className="muted">No items yet — tap a dish to add it.</p>
            ) : null}
            <ul className="lines">
              {(order?.lines || []).map((line) => {
                const onBill = lineHasInvoice(line);
                const voided = line.status === "void";
                // Show for any unbilled active line — open invoice on other lines OK
                const canVoid = !voided && !onBill && !closed;
                return (
                  <TicketLineRow
                    key={line.id}
                    line={line}
                    selectable={!onBill && !voided}
                    showCheck={!noTables}
                    showStatus={!noKitchen}
                    selected={selectedIds.has(line.id)}
                    selectDisabled={busy || invoiceOpen}
                    canChangeQty={canVoid && !invoiceOpen}
                    canVoid={canVoid}
                    canDiscount={canDiscountLine(line)}
                    canEditNote={kitchenNotes !== null && !closed && line.status === "pending"}
                    busy={busy}
                    money={money}
                    onToggle={() => toggleLine(line.id)}
                    onQty={(next) => void changeLineQty(line.id, next)}
                    onVoid={() => openVoidSheet(line.id, nameWithModifiers(line.name_snapshot, line.modifiers))}
                    onDiscount={() => openDiscountSheet(line.id)}
                    onEditNote={() => setNoteLineId(line.id)}
                  />
                );
              })}
            </ul>
            {!online && order?.lines.some((l) => l.status !== "pending" && l.status !== "void" && !lineHasInvoice(l)) ? (
              <p className="muted" style={{ marginTop: "0.5rem" }}>
                Offline: items already sent to the kitchen can&apos;t be reduced or voided until you reconnect.
              </p>
            ) : null}
            {/* Once a bill exists its summary below shows the sub total — no second row. */}
            {!invoice ? <TicketSubtotal totals={ticketTotals} money={money} packing={ticketPacking} /> : null}

            {invoice ? (
              <div style={{ marginTop: "0.85rem" }}>
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.5rem",
                    fontFamily: "var(--font-display), sans-serif",
                    fontSize: "1.15rem",
                  }}
                >
                  <span>{isProvisionalNumber(invoice.number) ? "Open bill (draft)" : `Invoice ${invoice.number}`}</span>
                  {invoiceOpen && invoice.number !== "OFFLINE" ? (
                    <Link
                      className="btn btn-ghost"
                      style={{ fontSize: "0.9rem" }}
                      href={`/pos/receipt/${invoice.id}`}
                    >
                      Print pre-bill
                    </Link>
                  ) : null}
                </div>
                <BillSummary invoice={invoice} amountPaid={amountPaid} amountDue={amountDue} />
                {(invoice.payments || []).length > 0 ? (
                  <ul className="lines" style={{ marginTop: "0.5rem" }}>
                    {invoice.payments!.map((p) => (
                      <li key={p.id}>
                        <span>
                          {p.method.toUpperCase()}
                          {p.reference ? <span className="muted"> · {p.reference}</span> : null}
                        </span>
                        <strong>{money(p.amount)}</strong>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}

            {invoiceOpen && invoice ? (
              <BuyerDetailsButton invoice={invoice} disabled={!canPay} onUpdated={setInvoice} />
            ) : null}

            {invoiceOpen && invoice ? (
              <PricingBox
                busy={busy}
                discType={discType}
                discValue={discValue}
                discReason={discReason}
                scType={scType}
                scValue={scValue}
                onDiscType={setDiscType}
                onDiscValue={setDiscValue}
                onDiscReason={setDiscReason}
                onScType={setScType}
                onScValue={setScValue}
                onApply={() => void applyPricing()}
              />
            ) : null}

            {openInvoiceId && invoice && canPay && !billHasPayments(invoice) && !invoice.is_no_charge ? (
              <BillNoChargeButton invoice={invoice} disabled={busy} onDone={() => void onBillNoChargeDone()} />
            ) : null}

            <div className="pay-methods" role="group" aria-label="Payment method">
              {(["cash", "upi", "card"] as PayMethod[]).map((m) => (
                <button
                  key={m}
                  type="button"
                  className={`pay-chip${payMethod === m ? " is-active" : ""}`}
                  aria-pressed={payMethod === m}
                  disabled={busy || !canPay}
                  onClick={() => setPayMethod(m)}
                >
                  {m.toUpperCase()}
                </button>
              ))}
            </div>
            {invoice && amountDue > 0 ? (
              <div className="field" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                <label htmlFor="pay-amount">Pay amount</label>
                <input
                  id="pay-amount"
                  inputMode="decimal"
                  value={payAmount}
                  onChange={(e) => setPayAmount(e.target.value)}
                  placeholder={amountDue.toFixed(2)}
                  disabled={busy || !canPay}
                />
              </div>
            ) : null}
            {payMethod === "upi" ? (
              <div className="field" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                <label htmlFor="upi-ref">UPI reference (optional)</label>
                <input
                  id="upi-ref"
                  value={upiRef}
                  onChange={(e) => setUpiRef(e.target.value)}
                  placeholder="Txn id / last 4"
                  disabled={busy || !canPay}
                />
              </div>
            ) : null}

            {invoiceOpen && noTables ? null : invoiceOpen ? (
              <p className="muted" style={{ marginTop: "0.75rem" }}>
                Finish <strong>Pay due · close</strong> for this invoice first.
                Then bill the other seat. Stay on this ticket (or come back to
                the same table).
              </p>
            ) : unbilledLines.length > 0 && !noTables ? (
              <p className="muted" style={{ marginTop: "0.75rem" }}>
                Check items (or Bill seat), then open bill. Nothing auto-selected.
              </p>
            ) : null}

            <div className="actions">
              {noKitchen ? null : (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy || !canSendKitchen}
                  onClick={() => void sendKitchen()}
                  aria-keyshortcuts="F2"
                >
                  {sendLabel} <span className="kbd-hint" aria-hidden="true">F2</span>
                </button>
              )}
              {!invoiceOpen && unbilledLines.length > 0 && !roleCanBill ? (
                <p className="muted" style={{ marginTop: "0.75rem" }}>
                  Waiters cannot create bills in this shop. Ask a cashier or
                  manager.
                </p>
              ) : null}
              {!invoiceOpen && unbilledLines.length > 0 && roleCanBill ? (
                <>
                  {noTables ? null : (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={busy || !canBillSelection}
                      onClick={() => void openBillSelected()}
                      aria-keyshortcuts={canBillSelection ? "F4" : undefined}
                    >
                      Bill selected ({selectedIds.size})
                      {canBillSelection ? <span className="kbd-hint" aria-hidden="true">F4</span> : null}
                    </button>
                  )}
                  <button
                    type="button"
                    className={`btn ${noTables ? "btn-primary" : "btn-secondary"}`}
                    disabled={busy || !canBillAll}
                    onClick={() => void openBillAll()}
                    aria-keyshortcuts={!canBillSelection ? "F4" : undefined}
                  >
                    {noTables ? "Bill" : "Bill all unbilled"}
                    {!canBillSelection ? <span className="kbd-hint" aria-hidden="true">F4</span> : null}
                  </button>
                  {(noTables ? [] : seatsOnTicket).map((s) => (
                    <button
                      key={s}
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => void openBillSeat(s)}
                    >
                      Bill seat {s}
                    </button>
                  ))}
                </>
              ) : null}
              {invoiceOpen && invoice && amountDue > 0 ? (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy || !canPay}
                  onClick={() => void addPayment()}
                >
                  Add {payMethod} pay
                </button>
              ) : null}
              {canCloseBill ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() => void closeBill()}
                  aria-keyshortcuts="F8"
                >
                  Close bill <span className="kbd-hint" aria-hidden="true">F8</span>
                </button>
              ) : invoiceOpen ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || !canPay}
                  onClick={() => void payRemainingAndClose()}
                  aria-keyshortcuts="F8"
                >
                  Pay due · close <span className="kbd-hint" aria-hidden="true">F8</span>
                </button>
              ) : null}
              {invoiceOpen && Number(invoice?.amount_paid ?? 0) <= 0 ? (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={() => void discardOpenBill()}
                >
                  Discard bill
                </button>
              ) : null}
              {canMove ? (
                <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => void openMoveSheet()}>
                  Move / merge
                </button>
              ) : null}
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy || !canCancel}
                onClick={() => void cancelTicket()}
              >
                Cancel ticket
              </button>
            </div>
          </section>
        </div>
      </main>

      {order ? (
        <div className="pos-dock" role="group" aria-label="Ticket actions">
          <button
            type="button"
            className="btn btn-ghost pos-dock__summary"
            onClick={() => {
              checkHeadingRef.current?.scrollIntoView({ block: "start", behavior: "smooth" });
              checkHeadingRef.current?.focus({ preventScroll: true });
            }}
          >
            <span>
              {activeLineCount} item{activeLineCount === 1 ? "" : "s"}
            </span>
            <small>{invoice ? `Due ${money(amountDue)}` : money(lineTotal)}</small>
          </button>
          {dockAction ? (
            <button
              type="button"
              className="btn btn-primary"
              disabled={dockAction.disabled}
              onClick={dockAction.run}
            >
              {dockAction.label}
            </button>
          ) : null}
        </div>
      ) : null}

      {pickItem ? (
        <AddItemSheet
          item={pickItem}
          qtys={pickQtys}
          busy={busy}
          money={money}
          error={error}
          kitchenNotes={kitchenNotes}
          onSetQty={setVariantQty}
          onConfirm={(modifierIds, kitchenNote) => void confirmAdd(modifierIds, kitchenNote)}
          onCancel={closeAddSheet}
        />
      ) : null}

      {voidTarget ? (
        <ReasonSheet
          title="Void line"
          reasons={VOID_REASONS}
          confirmLabel="Void item"
          danger
          busy={busy}
          error={error}
          onConfirm={(reason) => void confirmVoid(reason)}
          onCancel={closeVoidSheet}
        >
          {voidTarget.name} — remove from ticket (needs a reason).
        </ReasonSheet>
      ) : null}
      {leavePrompt ? (
        <ConfirmSheet
          title={
            leavePrompt === "paid"
              ? "Leave with a part-paid bill?"
              : leavePrompt === "printed"
                ? "Leave with a printed bill?"
                : "Discard the open bill?"
          }
          confirmLabel={leavePrompt === "discard" ? "Discard & leave" : "Leave bill open"}
          cancelLabel="Stay on bill"
          danger={leavePrompt === "discard"}
          busy={busy}
          onConfirm={() => void confirmLeave()}
          onCancel={() => setLeavePrompt(null)}
        >
          {leavePrompt === "paid"
            ? noTables
              ? "This bill already has a payment. It stays open — finish it from Unpaid bills."
              : "This bill already has a payment. It stays open — come back to this table to finish."
            : leavePrompt === "printed"
              ? noTables
                ? "The guest has this bill. It stays open — take the payment from Unpaid bills. To change it, use Discard bill (manager PIN)."
                : "The guest has this bill. It stays open — come back to this table to take the payment. To change it, use Discard bill (manager PIN)."
              : noTables
              ? "Items go back to unbilled so you can change them and bill again."
              : "Items go back to unbilled so you can change seats or items and bill again."}
        </ConfirmSheet>
      ) : null}
      {qtyCut ? (
        <ReasonSheet
          title={`Reduce ${qtyCut.name} to ${qtyCut.to}?`}
          reasons={VOID_REASONS}
          confirmLabel="Reduce"
          danger
          busy={busy}
          error={error}
          onConfirm={(reason) => void confirmQtyCut(reason)}
          onCancel={() => setQtyCut(null)}
        >
          Already sent to the kitchen — {qtyCut.from - qtyCut.to} will be voided. A manager
          PIN may be needed.
        </ReasonSheet>
      ) : null}
      {cancelSheetOpen && order ? (
        <ReasonSheet
          title={`Cancel ${order.number}?`}
          reasons={CANCEL_REASONS}
          confirmLabel="Cancel order"
          danger
          busy={busy}
          error={error}
          onConfirm={(reason) => void confirmCancelTicket(reason)}
          onCancel={() => setCancelSheetOpen(false)}
        >
          {isTakeaway ? "All items are voided." : "All items are voided and the table is freed."}
        </ReasonSheet>
      ) : null}
      {discountLine ? (
        <LineDiscountSheet
          line={discountLine}
          currency={currency}
          selfApproves={isManagerRole(session.user?.role)}
          onClose={() => setDiscountLineId(null)}
          onDone={(o, message) => void onLineDiscountDone(o, message)}
        />
      ) : null}
      {noteLine && order ? (
        <KitchenNoteSheet
          line={noteLine}
          orderId={order.id}
          kitchenNotes={kitchenNotes}
          menuItem={menu.find((m) => m.id === noteLine.menu_item) ?? null}
          onClose={() => setNoteLineId(null)}
          onDone={onKitchenNoteDone}
        />
      ) : null}
      {moveOpen && order && canMove ? (
        <TableMoveSheet
          order={order}
          initialLineIds={selectedIds}
          money={money}
          onClose={() => setMoveOpen(false)}
          onDone={onTableMoveDone}
        />
      ) : null}
      {helpOpen ? <ShortcutHelp onClose={() => setHelpOpen(false)} /> : null}
    </div>
  );
}

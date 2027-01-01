"use client";

import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AddItemSheet, SINGLE_QTY_KEY } from "@/components/pos/AddItemSheet";
import { BillEditFields } from "@/components/pos/BillEditFields";
import { MoreMenu, TileIcon } from "@/components/pos/BillPanelBits";
import { BillStrip } from "@/components/pos/BillStrip";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PosThumb } from "@/components/pos/PosThumb";
import { BillNoChargeButton, billHasPayments } from "@/components/pos/BillNoChargeButton";
import { BillSummary } from "@/components/pos/BillSummary";
import { BillToolSheet } from "@/components/pos/BillToolSheet";
import { BuyerDetailsButton } from "@/components/pos/BuyerDetailsSheet";
import { ParcelContactLine, ParcelContactSheet } from "@/components/pos/ParcelContact";
import { CashGiven } from "@/components/pos/CashGiven";
import { KitchenNoteSheet, type KitchenNoteSaved } from "@/components/pos/KitchenNoteSheet";
import { KitchenSlipsSheet } from "@/components/pos/KitchenSlipsSheet";
import { KotPrintStatus } from "@/components/pos/KotPrintStatus";
import { LineDiscountSheet } from "@/components/pos/LineDiscountSheet";
import { MergedTicketView } from "@/components/pos/MergedTicketView";
import { ParcelToggle, type ParcelOutcome } from "@/components/pos/ParcelToggle";
import { QuickReceipt } from "@/components/pos/QuickReceipt";
import { PricingBox, type PricingType } from "@/components/pos/PricingBox";
import { PosTopBar } from "@/components/pos/PosTopBar";
import { ShortcutHelp } from "@/components/pos/ShortcutHelp";
import { TableMoveSheet, type TableMoveOutcome } from "@/components/pos/TableMoveSheet";
import { TicketLineActions } from "@/components/pos/TicketLineRow";
import { TicketReceipt } from "@/components/pos/TicketReceipt";
import { cancelItemsBody, cutRows, cutText, cutValue, isSentLine, setCut, type Cuts } from "@/lib/pos/cancelItems";
import { TokenBadge } from "@/components/pos/TokenBadge";
import { UnpaidBillsMenu } from "@/components/pos/UnpaidBills";
import { nameWithModifiers } from "@/lib/lineModifiers";
import { applyAvailability, isUnavailable, unavailableItemId } from "@/lib/menuAvailability";
import { addMoney, formatCurrency } from "@/lib/money";
import { isOrderActive, isOrderClosed, isOrderMerged } from "@/lib/orderStatus";
import { displayBillNumber, isProvisionalNumber } from "@/lib/receipt";
import { CANCEL_REASONS, ReasonSheet, VOID_REASONS } from "@/components/pos/ReasonSheet";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { api, ApiError } from "@/lib/pos/api";
import { isLateBill } from "@/lib/pos/billAge";
import { reprintBill } from "@/lib/bills";
import { knownOpenOrder, refreshLiveFloor } from "@/lib/pos/liveFloor";
import {
  fetchMenuBundle,
  isMenuFresh,
  menuSnapshot,
  type MenuBundle,
  type PosShopPrefs,
} from "@/lib/pos/menuStore";
import { EDIT_OFFLINE_MESSAGE, loadEditTarget, useBillEdit } from "@/lib/pos/billEdit";
import { billPreviewKey, billPreviewRows, fetchBillPreview, type BillPreview } from "@/lib/pos/billPreview";
import { shortAge } from "@/lib/pos/billStrip";
import { discardsOnLeave, dropsOnLeave } from "@/lib/pos/leaveBill";
import { preBillStamp, usePreBillSlip } from "@/lib/pos/preBillSlip";
import { printOnBillPrinter } from "@/lib/pos/quickSale";
import {
  adjustmentTotals,
  canAdjustLine,
  LINE_DISCOUNT_OFFLINE_MESSAGE,
} from "@/lib/pos/lineDiscounts";
import { withLineKitchenNote } from "@/lib/pos/kitchenNotes";
import {
  addToCart,
  cartEntryForItem,
  cartEntryFromSheet,
  changeDue,
  compactPriceText,
  groupMenuRows,
  prefersMenuList,
  QUICK_COUNTER_LABEL,
  quickAddNeedsSheet,
  searchMenu,
  setCartQty,
  type QuickCartLine,
  type QuickTaxContext,
} from "@/lib/pos/quickBill";
import {
  isParcelOrder,
  PARCEL_NO_BILLING_MESSAGE,
  parcelMessage,
  previewTicketPacking,
  shopChargesPacking,
} from "@/lib/pos/packing";
import { loadCache } from "@/lib/pos/offline/cache";
import {
  INVOICE_RESOLVED_EVENT,
  type InvoiceResolved,
} from "@/lib/pos/offline/invoiceResolved";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import { offlineBillTotals } from "@/lib/pos/offlineBill";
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
import { usePosPrintGate, usePosShopShape } from "@/lib/pos/printGate";
import { PROMOTED, usePromotedItems } from "@/lib/pos/promoted";
import { stepKeep, type RemovableLine } from "@/lib/pos/removeItems";
import { openingCategory, TOP_SELLERS, useTopSellers } from "@/lib/pos/topSellers";
import { useUnpaidBills } from "@/lib/pos/unpaidBills";
import { usePosFeatures } from "@/lib/pos/usePosFeatures";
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
import { POS_KEYS, QUICK_KEYS, useShortcuts } from "@/lib/ui/shortcuts";
import { isOnline, useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

type PayMethod = "cash" | "upi" | "card";
type MenuVariant = MenuItem["variants"][number];

/** Background refresh of an open ticket (KDS status changes, other devices). */
const TICKET_POLL_MS = 15000;

/** Shown instead of queueing: a fired-line cut needs a manager PIN, which needs the server. */
const WAITER_NO_BILL = "Waiters cannot create bills in this shop. Ask a cashier or manager.";

const NO_BILL_PRINTER =
  "This shop has no bill printer set. Ask the owner to set one in Admin → Printer, or use More → Print from this device.";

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
  // A switch from Counter or another ticket starts with the menu it already had
  // (quick-bill.md § Switching screens); the server's answer replaces it.
  const [menu, setMenu] = useState<MenuItem[]>(() => menuSnapshot()?.items ?? []);
  const [categories, setCategories] = useState<CatalogCategory[]>(() => menuSnapshot()?.categories ?? []);
  const [menuCategory, setMenuCategory] = useState<string>(openingCategory);
  /** The cashier picked a chip: the first top-sellers load no longer switches to it. */
  const categoryPicked = useRef(false);
  const [menuQuery, setMenuQuery] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  /** Bumped after each online send-kitchen → KotPrintStatus watches the new KOTs. */
  const [kotSends, setKotSends] = useState(0);
  /** More → Kitchen slips (reprint a lost one). */
  const [slipsOpen, setSlipsOpen] = useState(false);
  const kotGate = usePosPrintGate("kot");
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
  /** Parcel customer sheet (takeaway-tokens.md § Parcel contact). */
  const [contactOpen, setContactOpen] = useState(false);
  /** Line whose Discount / NC sheet is open (line-discounts.md); online only. */
  const [discountLineId, setDiscountLineId] = useState<string | null>(null);
  /** Kitchen-note presets (kitchen-notes.md); null = older API / never fetched → no notes UI. */
  const [kitchenNotes, setKitchenNotes] = useState<KitchenNote[] | null>(() => menuSnapshot()?.notes ?? null);
  /** Pending line whose kitchen-note sheet is open (queued offline like qty changes). */
  const [noteLineId, setNoteLineId] = useState<string | null>(null);
  /** Lowering qty on a line already sent to the kitchen = partial void (reason + PIN). */
  /** Plates of sent dishes marked to cancel (− / bin); they go to the kitchen together. */
  const [cuts, setCuts] = useState<Cuts>({});
  const [cutSheetOpen, setCutSheetOpen] = useState(false);
  /** A draft bill is being discarded on the way out (taps wait), and its held tap's replay. */
  const leaving = useRef(false);
  const leaveReplay = useRef(false);
  const [discType, setDiscType] = useState<PricingType>("none");
  const [discValue, setDiscValue] = useState("");
  const [discReason, setDiscReason] = useState("");
  const [scType, setScType] = useState<PricingType>("none");
  const [scValue, setScValue] = useState("");
  const [waitersCanBill, setWaitersCanBill] = useState(() => menuSnapshot()?.prefs?.waiters_can_bill !== false);
  /** Shop charges packing on parcel orders (packing-charge.md) → Parcel chip + preview. */
  const [packingOn, setPackingOn] = useState(() => {
    const prefs = menuSnapshot()?.prefs;
    return prefs ? shopChargesPacking(prefs) : false;
  });
  /** Prices already include GST → the slip says "GST (included)". */
  const [pricesIncludeTax, setPricesIncludeTax] = useState(() => !!menuSnapshot()?.prefs?.prices_include_tax);
  /** Shop name at the top of the slip (`/tenant/settings/` name; else the shop code). */
  const [shopTitle, setShopTitle] = useState<string | null>(() => menuSnapshot()?.prefs?.name || null);
  /** Shop switches Edit items' estimate and PIN box follow (tax, GST-inclusive, PIN switch). */
  const [shopPrefs, setShopPrefs] = useState<PosShopPrefs | null>(() => menuSnapshot()?.prefs ?? null);
  /** Edit items (quick-bill.md § Edit items on a printed bill): the new rows from menu taps. */
  const [editLines, setEditLines] = useState<QuickCartLine[]>([]);
  /** The add sheet adds to Edit items instead of the order. */
  const [pickForEdit, setPickForEdit] = useState(false);
  /** One key per save attempt; a change after a sent attempt needs a new one (as on Counter). */
  const editKey = useRef<string | null>(null);
  const editKeySent = useRef(false);
  /** The bill saved with Save only: its slip is old, so the stamp says Updated (as on Counter). */
  const [editUpdated, setEditUpdated] = useState<string | null>(null);
  /** "Cash given…" helper under the bill (display only, as on Counter): the note the guest gave. */
  const [showGiven, setShowGiven] = useState(false);
  const [given, setGiven] = useState("");
  /** Table bill panel (quick-bill.md § Table bill panel): the line whose controls are open. */
  const [expandedLineId, setExpandedLineId] = useState<string | null>(null);
  /** More → Bill some items: tick boxes on the billable lines, then Bill selected. */
  const [selectMode, setSelectMode] = useState(false);
  /** Split pay / Discount open under the bill (both need the bill open). */
  const [panelTool, setPanelTool] = useState<null | "split" | "discount">(null);
  /** More → No charge / Customer · GST: bumped to open those sheets (their buttons are hidden). */
  const [ncRequest, setNcRequest] = useState(0);
  const [buyerRequest, setBuyerRequest] = useState(0);
  /** The unbilled lines' bill from the server, for the lines it was asked for (`key`). */
  const [preview, setPreview] = useState<{ key: string; data: BillPreview | null } | null>(null);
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
    // What the bill strip's last poll knows about this order lets its bill (or, with none, the
    // bill preview) load alongside the order instead of after it (quick-bill.md § Switching
    // screens). A guess that turns out wrong is just asked again below.
    const known = knownOpenOrder(orderId);
    const billAhead = known?.invoice
      ? api<Invoice>(`/billing/invoices/${known.invoice}/`).catch(() => null)
      : null;
    const previewAhead =
      known && !known.invoice && isOnline() ? fetchBillPreview(orderId).catch(() => undefined) : null;
    function applyBundle(bundle: MenuBundle) {
      // Shop prefs (any staff may read): waiters_can_bill + packing_charge_enabled.
      // A hiccup keeps what we had (first load: waiters may bill, no packing).
      const prefs: PosShopPrefs | null = bundle.prefs;
      if (prefs) {
        setWaitersCanBill(prefs.waiters_can_bill !== false);
        setPackingOn(shopChargesPacking(prefs));
        setPricesIncludeTax(!!prefs.prices_include_tax);
        setShopTitle(prefs.name || null);
        setShopPrefs(prefs);
      }
      setMenu(bundle.items);
      setCategories(bundle.categories);
      setKitchenNotes(bundle.notes);
    }
    // The menu a switch already has is used as it is; only a first load waits for the server's.
    const kept = menuSnapshot();
    try {
      const [o, bundle] = await Promise.all([api<Order>(`/orders/${orderId}/`), kept ?? fetchMenuBundle()]);
      applyBundle(bundle);
      setOrder(o);
      const unbilled = o.lines.filter(
        (l) => l.status !== "void" && !lineHasInvoice(l),
      );
      // Do not auto-check all lines — staff picks seat/items on purpose
      setSelectedIds(new Set());
      if (!o.invoice && previewAhead) {
        const data = await previewAhead;
        if (data !== undefined) setPreview({ key: billPreviewKey(o.lines, isParcelOrder(o)), data });
      }
      if (o.invoice) {
        const ahead = billAhead ? await billAhead : null;
        const inv = ahead?.id === o.invoice ? ahead : await api<Invoice>(`/billing/invoices/${o.invoice}/`);
        if (inv.status === "open") {
          setInvoice(inv);
          setPayAmount(inv.amount_due ?? inv.total);
          syncPricingForm(inv);
          // The panel's "Bill open" line says it; a note only when other items wait for a bill.
          if (unbilled.length > 0) {
            setNote(`Bill open — take its payment (Cash / UPI), then bill the other ${unbilled.length} item(s)`);
          }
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
      setError(null);
      // An aged kept menu is asked again once the ticket is up, so it never slows the order.
      if (kept && !isMenuFresh(kept)) {
        void fetchMenuBundle()
          .then(applyBundle)
          .catch(() => undefined);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      const cached = await loadCache();
      if (cached?.menu_items?.length) {
        setMenu((prev) => (prev.length ? prev : cached.menu_items));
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
      router.replace("/pos");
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

  /** Edit items on the open bill, shared with Counter (lib/pos/billEdit.ts). */
  const posFeatures = usePosFeatures();
  const editSettings = useMemo(
    () =>
      shopPrefs
        ? {
            currency_code: shopPrefs.currency_code || currency,
            tax_regime: shopPrefs.tax_regime as QuickTaxContext["tax_regime"],
            prices_include_tax: !!shopPrefs.prices_include_tax,
            packing_charge_enabled: !!shopPrefs.packing_charge_enabled,
            manager_pin_required: shopPrefs.manager_pin_required,
          }
        : null,
    [shopPrefs, currency],
  );
  const edit = useBillEdit({
    newLines: editLines,
    settings: editSettings,
    taxEnabled: posFeatures.features ? posFeatures.has("settings.tax") : undefined,
    selfApproves: isManagerRole(session.user?.role),
  });
  const editing = edit.editing;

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
  /**
   * The open bill's print-app slip (quick-bill.md § Pre-bill slip, the same stamp as Counter):
   * the bill counts as printed only when the print app says so. Grey PRINTING… while it is on
   * its way; red PRINTED (the bill's marker is fetched); amber NOT PRINTED with the reason, and
   * "tap Print bill" in the band. No pop-up.
   */
  const billSlip = usePreBillSlip({
    orderId,
    invoiceId: invoiceOpen && invoice ? invoice.id : null,
    enabled: session.ready && !!session.token && online,
    onDone: preBillSlipDone,
  });
  const slipSending = billSlip.slip?.state === "sending";
  const unbilledLines = useMemo(
    () => (order?.lines || []).filter((l) => l.status !== "void" && !lineHasInvoice(l)),
    [order],
  );

  // The bill as it would be now (Subtotal / GST / Total before Print bill or Cash), asked again
  // when the unbilled lines change. Offline or an older API: the slip shows the items' sum only.
  const previewFor = useMemo(() => billPreviewKey(order?.lines ?? [], parcel), [order, parcel]);
  const previewKnown = preview?.key === previewFor;
  useEffect(() => {
    if (!orderId || !order || closed || invoiceOpen || unbilledLines.length === 0 || !online) return;
    if (previewKnown) return;
    let live = true;
    const t = window.setTimeout(() => {
      fetchBillPreview(orderId)
        .then((data) => {
          if (live) setPreview({ key: previewFor, data });
        })
        .catch(() => {
          if (live) setPreview({ key: previewFor, data: null });
        });
    }, 200);
    return () => {
      live = false;
      window.clearTimeout(t);
    };
  }, [orderId, order, closed, invoiceOpen, unbilledLines.length, online, previewFor, previewKnown]);
  const shownPreview = previewKnown ? preview?.data ?? null : null;

  useEffect(() => {
    if (!invoiceOpen) setPanelTool(null);
    else setSelectMode(false);
  }, [invoiceOpen]);

  useEffect(() => {
    setGiven("");
    setShowGiven(false);
  }, [orderId]);

  // Another ticket opened from the strip: an unsaved edit of this one's bill is dropped.
  const endEdit = edit.end;
  useEffect(() => {
    endEdit();
    setEditLines([]);
    setEditUpdated(null);
    setCuts({});
    setCutSheetOpen(false);
  }, [orderId, endEdit]);

  // A note is a pop-up: it fades after a few seconds (errors stay until closed).
  useEffect(() => {
    if (!note) return;
    const t = window.setTimeout(() => setNote(null), 6000);
    return () => window.clearTimeout(t);
  }, [note]);
  /** Marked plates wait for Send cancel: no sending, billing or paying with the old count. */
  const cutting = useMemo(() => cutRows(order?.lines ?? [], cuts), [order, cuts]);
  const cutCount = cutting.reduce((n, r) => n + r.count, 0);
  const cutCounts = Object.fromEntries(cutting.map((r) => [r.line.id, r.count]));
  const canSendKitchen = cutCount === 0 && !noKitchen && !!order && !closed && pendingCount > 0;
  const canAdd = !!order && !closed;
  // New bill only when no open invoice (finish pay first)
  const roleCanBill =
    session.user?.role !== "waiter" || waitersCanBill;
  const canBillSelection =
    cutCount === 0 &&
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
  /** Top bar's Unpaid button, as on Counter (quick-bill.md § Unpaid bills); a pick pays it there. */
  const { bills: unpaidBills, now: unpaidNow } = useUnpaidBills(session.ready && !!session.token && roleCanBill);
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
  /**
   * A paid Counter / Takeaway ticket (no table): the menu stays live and a tap starts the next
   * bill on Quick bill (quick-bill.md § Table bill panel). A paid table keeps the faded menu.
   */
  const nextOnCounter = isTakeaway && roleCanBill && order?.status === "billed" && !invoiceOpen;
  /** The menu takes taps: they join this order, or start the next bill on Quick bill. */
  const menuLive = canAdd || nextOnCounter;
  const seatLabel = order?.table_label || (isTakeaway ? "Takeaway" : "Ticket");
  // A shop without tables came here from Quick bill ("Open as ticket"), so that is the way back;
  // a waiter who can't bill there came from Open orders (the Floor is off with Tables).
  const backToCounter = noTables && roleCanBill;
  const backHref = backToCounter ? "/pos/counter" : noTables ? "/pos/open" : "/pos/floor";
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
    setPickForEdit(false);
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
    if (pickForEdit) {
      confirmEditSheet(modifierOptionIds, kitchenNote);
      return;
    }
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
      // Already sent: the kitchen gets an ADD-ON slip for the extra plates; watch it print.
      if (line && line.status !== "pending") setKotSends((n) => n + 1);
    } catch (err) {
      markUnavailableFrom(err);
      setError(err instanceof ApiError ? err.message : "Qty update failed");
    } finally {
      setBusy(false);
    }
  }

  /** − / + / bin on a sent row: mark plates to cancel; nothing leaves until Send cancel. */
  function markCut(line: Order["lines"][number], count: number) {
    // Never queued: the manager approval can't be replayed, the sync would be refused.
    if (!isOnline()) {
      setError(OFFLINE_FIRED_CUT_MESSAGE);
      return;
    }
    setError(null);
    setCuts((prev) => setCut(prev, line, count));
  }

  async function confirmCuts(reason: string) {
    if (cutting.length === 0) return;
    const rows = cutting;
    if (!isOnline()) {
      setCutSheetOpen(false);
      setError(OFFLINE_FIRED_CUT_MESSAGE);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const o = await withManagerApproval(
        "void_line",
        (headers) =>
          api<Order>(`/orders/${orderId}/cancel-items/`, {
            method: "POST",
            body: cancelItemsBody(rows, reason),
            headers,
          }),
        {
          objectType: "Order",
          objectId: orderId,
          amount: cutValue(rows),
          description: `Cancel ${cutText(rows)} · ${reason}`,
        },
      );
      setOrder(o);
      setCuts({});
      setCutSheetOpen(false);
      setExpandedLineId(null);
      setSelectedIds(new Set());
      setNote(`Cancelled ${cutText(rows)}`);
      setKotSends((n) => n + 1); // one CANCEL slip per kitchen
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      // No clear answer: it may have gone through. Drop the marks, show the order as it is now.
      const unsure = isNetworkError(err) || (err instanceof ApiError && err.status >= 500);
      if (unsure || (err instanceof ApiError && err.status === 409)) {
        setCutSheetOpen(false);
        setCuts({});
        await load(); // clears the error line, so the message comes after it
        if (unsure) {
          setError("The connection broke while cancelling, so it may already be cancelled. Check the items before you cancel again.");
          return;
        }
      }
      setError(err instanceof ApiError ? err.message : "Cancel failed");
    } finally {
      setBusy(false);
    }
  }

  /** Server says not available / removed (item-availability.md): grey the tile instead of waiting for a reload. */
  function markUnavailableFrom(err: unknown) {
    const id = unavailableItemId(err);
    if (id) setMenu((prev) => applyAvailability(prev, [id], false));
  }

  /** Quick bill, empty or with the tapped item: the next customer after a paid Counter ticket. */
  function newCounterBill(item?: MenuItem) {
    router.push(item ? `/pos/counter?add=${encodeURIComponent(item.id)}` : "/pos/counter");
  }

  function onTapAdd(item: MenuItem) {
    if (nextOnCounter && !busy && !isUnavailable(item)) {
      newCounterBill(item);
      return;
    }
    if (!canAdd || busy || isUnavailable(item)) return;
    // A printed bill: the dish goes on that bill (Edit items), not on a second bill later.
    if (editing || billEditable) {
      addForEdit(item);
      return;
    }
    setError(null);
    setPickForEdit(false);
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

  // ---- Edit items on the open bill (quick-bill.md § Edit items on a printed bill) ----

  /** "Token 5" for a Counter / takeaway ticket, "Table T2" for a table. */
  function editLabel(o: Order): string {
    if (!o.table) return o.token_label || (o.token_number ? `Token ${o.token_number}` : seatLabel);
    return `Table ${seatLabel}`;
  }

  /** Edit items on the open bill, with the first new rows (a menu tap) when there are some. */
  async function startTicketEdit(first: QuickCartLine[] = []) {
    if (!order || !invoice || busy || cutsFirst()) return;
    if (!isOnline()) {
      setError(EDIT_OFFLINE_MESSAGE);
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const label = editLabel(order);
      const target = await loadEditTarget(invoice.id, {
        orderId: order.id,
        token: label,
        title: label,
        takeaway: parcel,
        currency,
      });
      if (!target) {
        setError("This bill was already paid or cancelled.");
        void load();
        return;
      }
      edit.begin(target);
      setEditLines(first);
      editKey.current = null;
      editKeySent.current = false;
      setExpandedLineId(null);
      setPanelTool(null);
      setShowGiven(false);
      setGiven("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open the bill — check your connection");
    } finally {
      setBusy(false);
    }
  }

  function cancelTicketEdit() {
    edit.end();
    setEditLines([]);
    editKey.current = null;
    editKeySent.current = false;
    setError(null);
  }

  /** Something in the edit changed: a key already sent is spent (Counter's new attempt). */
  function editTouched() {
    if (editKeySent.current) {
      editKey.current = null;
      editKeySent.current = false;
    }
    setError(null);
  }

  function changeEditLines(next: QuickCartLine[]) {
    setEditLines(next);
    editTouched();
  }

  function setTicketEditRow(key: string, next: (line: RemovableLine, kept: number) => number) {
    if (busy || !edit.setRow(key, next)) return;
    editTouched();
  }

  /** A menu tap while the bill is open: into Edit items with it (sizes / options: the sheet first). */
  function addForEdit(item: MenuItem) {
    setError(null);
    if (quickAddNeedsSheet(item)) {
      setPickForEdit(true);
      setPickItem(item);
      setPickQtys(item.variants.length > 1 ? Object.fromEntries(item.variants.map((v) => [v.id, 0])) : { [SINGLE_QTY_KEY]: 1 });
      return;
    }
    const lines = addToCart(editing ? editLines : [], cartEntryForItem(item));
    if (editing) changeEditLines(lines);
    else void startTicketEdit(lines);
  }

  function confirmEditSheet(optionIds: string[], kitchenNote: string) {
    const item = pickItem;
    if (!item) return;
    const before = editing ? editLines : [];
    let next = before;
    if (item.variants.length > 1) {
      for (const v of item.variants) {
        const q = pickQtys[v.id] ?? 0;
        if (q > 0) next = addToCart(next, cartEntryFromSheet(item, v.id, optionIds, kitchenNote), q);
      }
      if (next === before) {
        setError("Set quantity on at least one size");
        return;
      }
    } else {
      const q = Math.max(1, pickQtys[SINGLE_QTY_KEY] ?? 1);
      next = addToCart(next, cartEntryFromSheet(item, item.variants[0]?.id ?? null, optionIds, kitchenNote), q);
    }
    resetAddSheet();
    if (editing) changeEditLines(next);
    else void startTicketEdit(next);
  }

  /**
   * Save the edit (`quick-edit`): new rows (an ADD-ON KOT for the kitchen) and rows taken off in
   * one go, on the same bill; with `printPreBill` the updated bill prints.
   */
  async function saveTicketEdit(printPreBill: boolean): Promise<Invoice | null> {
    if (!editing || busy) return null;
    if (!editKey.current) editKey.current = newClientUuid();
    const hadNew = editLines.length > 0;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const out = await edit.save(printPreBill, editKey.current);
      if (!out.ok) {
        if (out.sent) editKeySent.current = true;
        if (out.refused) {
          editKey.current = null;
          editKeySent.current = false;
        }
        if (out.closed) {
          setEditLines([]);
          void load();
        }
        if (out.err) markUnavailableFrom(out.err);
        if (out.error) setError(out.error);
        return null;
      }
      editKey.current = null;
      editKeySent.current = false;
      setEditLines([]);
      const inv = out.saved.invoice;
      setOrder(out.saved.order);
      setInvoice(inv);
      setPayAmount(inv.amount_due ?? inv.total);
      syncPricingForm(inv);
      if (hadNew) setKotSends((n) => n + 1);
      setEditUpdated(printPreBill ? null : inv.id);
      if (printPreBill && out.saved.preBillJobId) billSlip.watch(out.saved.preBillJobId, inv.id);
      setNote(printPreBill ? "Bill updated." : "Bill updated — not printed. Tap Reprint for the guest.");
      return inv;
    } finally {
      setBusy(false);
    }
  }

  /** Cash / UPI / Card while editing: save without a new slip, then take the payment and close. */
  async function ticketEditAndPay(method: PayMethod) {
    const inv = await saveTicketEdit(false);
    if (!inv) return;
    setNote(null);
    setBusy(true);
    setPayMethod(method);
    try {
      await settleInvoice(inv, method);
    } catch (err) {
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        return;
      }
      setError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : "Payment failed");
    } finally {
      setBusy(false);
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

  /** Send the new (pending) lines to the kitchen; throws on failure. Returns the note to show. */
  async function fireKitchen(): Promise<string> {
    if (!order) throw new Error("No order");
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
      return "Offline — send-kitchen queued.";
    }
    setOrder(result.data);
    setKotSends((n) => n + 1);
    return order.status === "open" ? "Sent to kitchen" : `Fired ${pendingCount} new line(s) to kitchen`;
  }

  async function sendKitchen() {
    if (!order) return;
    setBusy(true);
    setError(null);
    try {
      setNote(await fireKitchen());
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
      window.setTimeout(() => router.push(backHref), 700);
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
      const packingApplied = isParcelOrder(order) && packingOn;
      // Offline ESTIMATE with the shop's own tax settings and each dish's GST rate, like the
      // server; the real bill replaces it as soon as the queued order.bill syncs.
      const totals = offlineBillTotals(
        lines,
        menu,
        {
          // Settings never loaded on this device: the menu price as it stands, nothing added.
          ...(editSettings ?? { currency_code: currency, prices_include_tax: true }),
          tax_enabled: posFeatures.features ? posFeatures.has("settings.tax") : undefined,
        },
        { parcel: packingApplied },
      );
      const provisional: Invoice = {
        id: client_uuid,
        number: "OFFLINE",
        status: "open",
        ...totals,
        packing_applied: packingApplied,
        prices_include_tax: editSettings?.prices_include_tax ?? true,
        amount_paid: "0.00",
        amount_due: totals.total,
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
      setSelectMode(false);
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
        `Paid bill closed. ${left.length} item(s) left — tap Cash / UPI to bill them, or Print bill.`,
      );
      return;
    }
    // Paid and closed: stay on the table with the PAID slip, like Quick bill — the server sends
    // the bill to the bill printer on close; no print screen (quick-bill.md § Table bill panel).
    const inv = await api<Invoice>(`/billing/invoices/${closedInvoiceId}/`);
    setInvoice(inv);
    setPayAmount("0.00");
    setSelectedIds(new Set());
    const next = !o.table && roleCanBill ? "tap an item for the next bill." : "pick the next table or Counter.";
    setNote(`Paid ✓ ${formatCurrency(inv.total, inv.currency_code || currency)} · bill ${displayBillNumber(inv.number)} closed — ${next}`);
    void refreshLiveFloor(true);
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

  /**
   * Pay what is due on `inv` with `method` (UPI reference from the split box, if typed) and
   * close it; throws on failure. Offline: payment + close are queued.
   */
  async function settleInvoice(inv: Invoice, method: PayMethod) {
    const due = Number(inv.amount_due ?? inv.total);
    if (due > 0) {
      const payKey = paymentAttemptKey(inv.id, method, due.toFixed(2));
      const pay = await mutateOrQueue({
        path: `/billing/invoices/${inv.id}/payments/`,
        method: "POST",
        body: {
          method,
          amount: due.toFixed(2),
          reference: method === "upi" ? upiRef.trim() : "",
          idempotency_key: payKey,
        },
        kind: "billing.pay",
        client_uuid: payKey,
      });
      settlePaymentAttempt(inv.id, method, due.toFixed(2));
      if ("queued" in pay && pay.queued) {
        const closeQ = await mutateOrQueue({
          path: `/billing/invoices/${inv.id}/close/`,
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
      path: `/billing/invoices/${inv.id}/close/`,
      method: "POST",
      body: {},
      kind: "billing.close",
    });
    if ("queued" in close && close.queued) {
      setNote("Offline — close bill queued. Syncs when online.");
      return;
    }
    await afterInvoiceClosed(inv.id);
  }

  /** The open bill, or a new one for every unbilled item (new items go to the kitchen first). */
  async function billForPanel(): Promise<Invoice> {
    if (invoiceOpen && invoice) return invoice;
    if (canSendKitchen) await fireKitchen();
    return billLines({});
  }

  /**
   * **Cash / UPI / Card** on the table bill (quick-bill.md § Table bill panel): one tap bills
   * every unbilled item (or takes the open bill), pays what is due and closes it — the same
   * steps as Bill all → Pay due · close, so offline still queues. A bill already paid in full
   * (split pay) just closes.
   */
  async function payNow(method: PayMethod) {
    if (!order || busy) return;
    if (editing) {
      void ticketEditAndPay(method);
      return;
    }
    if (!roleCanBill) {
      setError(WAITER_NO_BILL);
      return;
    }
    if (canCloseBill) {
      void closeBill();
      return;
    }
    if (!(invoiceOpen && invoice) && !canBillAll) {
      setNote("Nothing left to bill on this ticket.");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    setPayMethod(method);
    try {
      await settleInvoice(await billForPanel(), method);
    } catch (err) {
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        return;
      }
      setError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  /**
   * **Print bill** (pay later): opens the bill for every unbilled item (or takes the open one)
   * and sends it to the bill printer; the guest pays later with Cash / UPI. No bill printer on
   * this shop → the receipt screen prints from the browser.
   */
  async function printNow() {
    if (editing) {
      void saveTicketEdit(true);
      return;
    }
    if (!order || busy || slipSending) return;
    if (!roleCanBill) {
      setError(WAITER_NO_BILL);
      return;
    }
    if (!(invoiceOpen && invoice) && !canBillAll) {
      setNote("Nothing left to bill on this ticket.");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    let inv: Invoice | null = null;
    try {
      inv = await billForPanel();
      if (inv.number === "OFFLINE") {
        setNote("Offline — bill opened (estimate). Print it when you're back online.");
        return;
      }
      const sent = await printOnBillPrinter(inv.id);
      setEditUpdated(null);
      // A pre-bill: the stamp on the bill says PRINTING… → PRINTED / NOT PRINTED (no pop-up).
      if (sent.kind === "pre_bill") billSlip.watch(sent.print_job_id, inv.id);
      else setNote("Bill sent to the printer.");
      await refreshInvoice(inv.id).catch(() => undefined);
    } catch (err) {
      if (err instanceof ApiError && err.code === "no_bill_printer") {
        setError(NO_BILL_PRINTER);
        if (inv) await refreshInvoice(inv.id).catch(() => undefined);
        return;
      }
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        return;
      }
      setError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : "Could not print the bill");
    } finally {
      setBusy(false);
    }
  }

  /** The print app answered for the pre-bill slip: the stamp on the bill shows it (PRINTED or
   * NOT PRINTED, like Counter; no pop-up). Take the bill's printed mark only (a full refresh
   * would reset a bill form the cashier may be typing in). */
  function preBillSlipDone() {
    const id = invoice?.id;
    if (!id) return;
    void api<Invoice>(`/billing/invoices/${id}/`)
      .then((fresh) =>
        setInvoice((prev) =>
          prev && prev.id === fresh.id ? { ...prev, pre_bill_printed_at: fresh.pre_bill_printed_at ?? null } : prev,
        ),
      )
      .catch(() => undefined);
  }

  /**
   * **Print again** on a paid table bill: the ORIGINAL when the shop did not print it at close,
   * else a DUPLICATE copy (manager PIN for staff, audited) — both to the bill printer, no screen.
   */
  async function reprintNow() {
    if (!invoice || busy) return;
    const inv = invoice;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      try {
        await printOnBillPrinter(inv.id);
        setNote("Bill sent to the printer.");
        return;
      } catch (err) {
        if (!(err instanceof ApiError && err.code === "already_printed")) throw err;
      }
      await withManagerApproval("reprint", (headers) => reprintBill(api, inv.id, headers), {
        objectType: "Invoice",
        objectId: inv.id,
        description: `Reprint ${displayBillNumber(inv.number)} (prints as DUPLICATE)`,
      });
      setNote("Copy sent to the printer — it says DUPLICATE.");
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      if (err instanceof ApiError && err.code === "no_bill_printer") {
        setError(NO_BILL_PRINTER);
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not print the bill");
    } finally {
      setBusy(false);
    }
  }

  /** **Split pay** / **Discount**: both work on the open bill, so open one first if needed. */
  async function openTool(tool: "split" | "discount") {
    if (!order || busy) return;
    if (panelTool === tool) {
      setPanelTool(null);
      return;
    }
    if (!roleCanBill) {
      setError(WAITER_NO_BILL);
      return;
    }
    if (!(invoiceOpen && invoice)) {
      if (!canBillAll) {
        setNote("Nothing left to bill on this ticket.");
        return;
      }
      setBusy(true);
      setError(null);
      setNote(null);
      try {
        await billForPanel();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : "Bill failed");
        return;
      } finally {
        setBusy(false);
      }
    }
    if (tool === "split") setPayAmount("");
    setPanelTool(tool);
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
   * Leaving with the bill open (Back, a tab in the top bar, a chip in the bill strip, the name
   * menu's Account) never asks (quick-bill.md § Leaving an open bill). A draft bill
   * (`discardsOnLeave`) is discarded on the way out, so its items are unbilled again; a ticket
   * with no items (`dropsOnLeave`) is removed or cancelled by the server (§ Leaving an empty
   * bill). The tap is held for that and replayed. Anything else stays open and the tap goes
   * straight through.
   */
  function guardLeave(e: React.MouseEvent) {
    if (leaveReplay.current) return;
    const target = (e.target as HTMLElement).closest<HTMLElement>("a[href], button[data-leaves]");
    if (!target || target.getAttribute("aria-current") === "true" || target.getAttribute("target") === "_blank") return;
    if (!leaving.current) {
      if (busy) return;
      if (order && online && dropsOnLeave(order)) {
        const empty = order;
        void leaveDropping(() => dropEmptyOrder(empty), target);
      } else if (!slipSending && invoiceOpen && invoice && discardsOnLeave(invoice, unbilledLines.length)) {
        const draft = invoice.id;
        void leaveDropping(() => api(`/billing/invoices/${draft}/discard/`, { method: "POST", body: {} }), target);
      } else {
        return;
      }
    }
    e.preventDefault();
    e.stopPropagation();
  }

  /** An empty ticket on the way out; changes still queued for it land first (it then has items). */
  async function dropEmptyOrder(empty: Order) {
    if (outboxJobsForOrder(await listOutboxJobs().catch(() => []), empty).length > 0) return;
    await api(`/orders/${empty.id}/drop-empty/`, { method: "POST", body: {} });
  }

  async function leaveDropping(drop: () => Promise<unknown>, target: HTMLElement) {
    leaving.current = true;
    setBusy(true);
    try {
      // No keypad here: if the server refuses (printed on another device meanwhile, offline,
      // paid elsewhere, a dish just added on another device) the bill or ticket just stays
      // open, which is fine for walking away.
      await drop();
      void refreshLiveFloor(true);
    } catch {
      // Kept open — the table shows it and Cash / UPI take it when the guest pays.
    } finally {
      leaving.current = false;
      setBusy(false);
    }
    if (target.isConnected) {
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
  /**
   * The open bill can be changed here (quick-bill.md § Edit items on a printed bill): a billing
   * role, nothing paid on it yet, not complimentary, the order still running. A tap on the bill
   * or a menu tap opens Edit items; otherwise menu taps join the order as before.
   */
  const billEditable =
    !!order &&
    !!invoice &&
    invoiceOpen &&
    invoice.number !== "OFFLINE" &&
    roleCanBill &&
    amountPaid <= 0 &&
    !invoice.is_no_charge &&
    isOrderActive(order.status);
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

  /** Top sellers chip, as on Counter (quick-bill.md § Short codes and top sellers). */
  const { topItems, topRank, showTopChip } = useTopSellers(menu, session.ready && !!session.token);

  // Open on Top sellers once they're known, unless the cashier already picked a chip.
  useEffect(() => {
    if (showTopChip && !categoryPicked.current) setMenuCategory(TOP_SELLERS);
    if (!showTopChip && menuCategory === TOP_SELLERS) setMenuCategory("all");
  }, [showTopChip, menuCategory]);

  /** Promoted chip and tiles, as on Counter (promote-item.md § Web POS). Never opens on it. */
  const promo = usePromotedItems(menu, session.ready && !!session.token);
  const promotedCount = promo.promotedItems.length;
  useEffect(() => {
    if (promotedCount === 0 && menuCategory === PROMOTED) setMenuCategory("all");
  }, [promotedCount, menuCategory]);

  function pickCategory(next: string) {
    categoryPicked.current = true;
    setMenuCategory(next);
  }

  // Search looks through the whole menu (short code, first letters, word, name) as on Counter;
  // without it, the chip.
  const filteredMenu = useMemo(() => {
    if (menuQuery.trim()) return searchMenu(menu, menuQuery, topRank);
    if (menuCategory === PROMOTED) return promo.promotedItems;
    if (menuCategory === TOP_SELLERS) return topItems;
    if (menuCategory === "all") return menu;
    return menu.filter((item) => item.category_name === menuCategory);
  }, [menu, menuCategory, menuQuery, topItems, topRank, promo.promotedItems]);

  const sendLabel =
    order?.status === "open" || !order
      ? "Send kitchen"
      : `Fire new (${pendingCount})`;

  /** A key pressed with plates marked to cancel: say what to do first. */
  function cutsFirst(): boolean {
    if (cutCount === 0) return false;
    setNote("Send the cancel to the kitchen first, or tap Undo.");
    return true;
  }

  /** F4: Bill selected while ticking items (More → Bill some items), else Print bill. */
  function billShortcut() {
    if (cutsFirst()) return;
    if (selectMode && canBillSelection) void openBillSelected();
    else if (paidBill) void reprintNow();
    else void printNow();
  }

  function sendShortcut() {
    if (cutsFirst()) return;
    if (canSendKitchen) void sendKitchen();
    else if (noKitchen) setNote("This shop has no kitchen screen or KOT printer — take the payment with F8 / F9.");
    else setNote(pendingCount === 0 ? "Nothing new to send to the kitchen." : "This ticket can't be sent now.");
  }

  // Quick bill's keys (quick-bill.md § Table bill panel): F4 print bill, F8 cash, F9 UPI,
  // F6 discount, F7 split pay; F2 stays Send to kitchen; Esc New bill on a paid Counter ticket.
  useShortcuts(
    {
      [POS_KEYS.search]: () => {
        if (!menuLive) return;
        searchRef.current?.focus();
        searchRef.current?.select();
      },
      [POS_KEYS.help]: () => setHelpOpen(true),
      [POS_KEYS.helpAlt]: () => setHelpOpen(true),
      [POS_KEYS.sendKot]: () => !busy && !editing && sendShortcut(),
      [QUICK_KEYS.printBill]: () => !busy && billShortcut(),
      [QUICK_KEYS.cash]: () => !busy && !cutsFirst() && void payNow("cash"),
      [QUICK_KEYS.upi]: () => !busy && !cutsFirst() && void payNow("upi"),
      [QUICK_KEYS.discount]: () => !busy && !editing && !cutsFirst() && void openTool("discount"),
      [QUICK_KEYS.split]: () => !busy && !editing && !cutsFirst() && void openTool("split"),
      // Only then: Esc keeps its usual meaning everywhere else on the ticket.
      ...(editing
        ? { [QUICK_KEYS.keepUnpaid]: () => !busy && cancelTicketEdit() }
        : nextOnCounter
          ? { [QUICK_KEYS.keepUnpaid]: () => !busy && newCounterBill() }
          : {}),
    },
    !!order,
  );

  /** What Cash / UPI would take now: the edited bill, the open bill's due, else the preview's total. */
  const payText =
    editing && edit.estimate
      ? money(edit.estimate.totals.total)
      : invoiceOpen && invoice
        ? money(amountDue)
        : shownPreview
          ? money(shownPreview.total)
          : "";
  /** Edit items: Cash / UPI save the change and take the payment, once there is a change. */
  const editReady = !!editing && edit.changed && !edit.empty;
  const canTapPay = editing
    ? editReady
    : cutCount === 0 && roleCanBill && !closed && ((invoiceOpen && !!invoice) || canBillAll);

  /** One contextual primary action for the phone/portrait dock. */
  const dockAction: { label: string; run: () => void; disabled: boolean } | null = !order
    ? null
    : editing
      ? { label: payText ? `Cash ${payText}` : "Cash", run: () => void payNow("cash"), disabled: busy || !editReady }
      : cutCount > 0
      ? { label: `Send cancel · ${cutCount}`, run: () => setCutSheetOpen(true), disabled: busy }
      : canSendKitchen
      ? { label: sendLabel, run: () => void sendKitchen(), disabled: busy }
      : canCloseBill
        ? { label: "Close bill", run: () => void closeBill(), disabled: busy }
        : canTapPay
          ? { label: payText ? `Cash ${payText}` : "Cash", run: () => void payNow("cash"), disabled: busy }
          : nextOnCounter
            ? { label: "New bill", run: () => newCounterBill(), disabled: busy }
            : null;
  const activeLineCount = (order?.lines || []).filter((l) => l.status !== "void").length;

  // ---- table bill panel (quick-bill.md § Table bill panel) ----
  const shopName = shopTitle || session.slug || "Bill";
  const openNow = Date.now();
  const orderAge = order && isOrderActive(order.status) ? shortAge(order.created_at, openNow) : "";
  const orderLate = !!order?.created_at && isOrderActive(order.status) && isLateBill(order.created_at, openNow);
  const headSub = order
    ? [
        !isTakeaway && order.table_capacity ? `${order.table_capacity} seats` : "",
        waiterLabel(order.taken_by) || "",
        order.status !== "open" ? ORDER_STATUS_LABEL[order.status] || order.status.replace(/_/g, " ") : "",
        order.number,
        // The business buyer on the open bill (was in the band above the bill).
        invoiceOpen && invoice ? invoice.buyer_name || invoice.buyer_gstin || "" : "",
      ]
        .filter(Boolean)
        .join(" · ")
    : "…";
  const taxLabel = pricesIncludeTax ? "GST (included)" : "GST";
  /** Same words as Counter: a Counter bill (no table, label "Counter") is Eat here. */
  const orderTypeLabel = parcel
    ? "Parcel"
    : isTakeaway && order?.table_label !== QUICK_COUNTER_LABEL
      ? "Takeaway"
      : "Eat here";
  /** The order's last bill is paid and closed: the panel shows PAID and Print again. */
  const paidBill = !!invoice && invoice.status === "closed" && closed && !cancelled ? invoice : null;
  const paidMethods = paidBill
    ? Array.from(new Set((paidBill.payments || []).map((p) => p.method.toUpperCase()))).join(" + ")
    : "";
  /** What Cash takes now (the open bill's due, else the preview's total), for "Cash given…". */
  const cashTotal =
    editing && edit.estimate
      ? edit.estimate.totals.total
      : invoiceOpen && invoice
        ? String(invoice.amount_due ?? invoice.total)
        : shownPreview
          ? shownPreview.total
          : "";
  /** "Return ₹X" on the paid bill when it was paid in cash and the note was typed. */
  const givenChange =
    paidBill && given && (paidBill.payments || []).some((p) => p.method === "cash")
      ? changeDue(String(paidBill.total), given)
      : null;
  const slipStamp = paidBill
    ? { title: "Paid", sub: paidMethods || money(paidBill.total), tone: "paid" as const }
    : invoiceOpen && invoice && editUpdated === invoice.id
      ? { title: "Updated", sub: "Not paid", tone: "printed" as const }
      : invoiceOpen && billSlip.slip
        ? preBillStamp(billSlip.slip)
        : invoiceOpen && invoice?.pre_bill_printed_at
          ? preBillStamp({ state: "printed", error: "" })
          : null;
  const printLabel = invoice?.pre_bill_printed_at && invoiceOpen ? "Reprint" : "Print bill";
  const slipTotals = invoice ? (
    <>
      <BillSummary invoice={invoice} amountPaid={amountPaid} amountDue={amountDue} compact={invoiceOpen} />
      {(invoice.payments || []).length > 0 ? (
        <ul className="lines tb-payments">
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
    </>
  ) : unbilledLines.length === 0 ? null : shownPreview ? (
    <dl className="qr-totals">
      {billPreviewRows(shownPreview, taxLabel).map((r) => (
        <div key={r.key}>
          <dt>{r.label}</dt>
          <dd>
            {r.sign}
            {money(r.amount)}
          </dd>
        </div>
      ))}
      <div className="qr-totals__grand">
        <dt>Total</dt>
        <dd>{money(shownPreview.total)}</dd>
      </div>
    </dl>
  ) : (
    <dl className="qr-totals">
      <div>
        <dt>Items</dt>
        <dd>{money(lineTotal)}</dd>
      </div>
      <div className="qr-totals__grand">
        <dt>Total</dt>
        <dd>{online && !previewKnown ? "…" : `${money(lineTotal)} + ${taxLabel}`}</dd>
      </div>
    </dl>
  );
  const moreItems: { label: string; hint: string; disabled?: boolean; onSelect: () => void }[] = [
    ...(roleCanBill && !noTables && !invoiceOpen && !closed && unbilledLines.length > 1
      ? [
          {
            label: "Bill some items",
            hint: "Tick the items for a separate bill",
            onSelect: () => {
              setSelectedIds(new Set());
              setSelectMode(true);
            },
          },
        ]
      : []),
    ...(roleCanBill && !noTables && !invoiceOpen && !closed
      ? seatsOnTicket.map((seat) => ({
          label: `Bill seat ${seat}`,
          hint: "Only this seat's items",
          onSelect: () => void openBillSeat(seat),
        }))
      : []),
    ...(roleCanBill && canBillAll
      ? [{ label: "Open bill", hint: "Bill every item now; print or pay later", onSelect: () => void openBillAll() }]
      : []),
    ...(((invoiceOpen && invoice) || paidBill) && invoice && invoice.number !== "OFFLINE"
      ? [
          {
            label: "Print from this device",
            hint: "The browser's print, for a shop without a bill printer",
            onSelect: () => router.push(`/pos/receipt/${invoice.id}`),
          },
        ]
      : []),
    ...(openInvoiceId && invoice && canPay && !billHasPayments(invoice) && !invoice.is_no_charge
      ? [
          {
            label: "No charge (whole bill)",
            hint: "Complimentary: total 0 (reason, manager PIN)",
            onSelect: () => setNcRequest((n) => n + 1),
          },
        ]
      : []),
    ...(invoiceOpen && invoice && canPay
      ? [
          {
            label: invoice.buyer_name || invoice.buyer_gstin ? "Customer / GST: change" : "Customer / GST details",
            hint: "Business bill with the customer's GSTIN",
            onSelect: () => setBuyerRequest((n) => n + 1),
          },
        ]
      : []),
    ...(invoiceOpen && amountPaid <= 0
      ? [{ label: "Discard bill", hint: "Items go back to unbilled", onSelect: () => void discardOpenBill() }]
      : []),
    ...(canMove
      ? [{ label: "Move / merge", hint: "Another table, or join tables", onSelect: () => void openMoveSheet() }]
      : []),
    ...(kotGate === "on" && (order?.lines ?? []).some((l) => l.status !== "pending")
      ? [
          {
            label: "Kitchen slips",
            hint: "See what printed, or reprint a lost slip",
            onSelect: () => setSlipsOpen(true),
          },
        ]
      : []),
    ...(canCancel ? [{ label: "Cancel ticket", hint: "Voids every item (needs a reason)", onSelect: cancelTicket }] : []),
  ];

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
        >
          <UnpaidBillsMenu
            bills={unpaidBills}
            now={unpaidNow}
            disabled={busy}
            money={(v, cur) => formatCurrency(v, cur || currency)}
            leaves
            onPick={(b) => router.push(`/pos/counter?settle=${encodeURIComponent(b.id)}`)}
          />
        </PosTopBar>
        <BillStrip active={orderId} onError={setError} onNote={setNote} />
      </div>
      <main className="main main--ticket">
        {/* Pop-up notes over the screen (quick-bill.md § Table bill panel): they never push the
            bill down. A note fades by itself, an error stays until closed, the KOT chip fades
            once everything printed. */}
        <div className="pos-toasts">
          {error ? (
            <div
              className={`pos-toast is-error${error === OFFLINE_FIRED_CUT_MESSAGE || error === TABLE_MOVES_OFFLINE_MESSAGE || error === LINE_DISCOUNT_OFFLINE_MESSAGE ? " offline-block" : ""}`}
              role="alert"
            >
              <span>{error}</span>
              <button type="button" className="pos-toast__close" aria-label="Close message" onClick={() => setError(null)}>
                ✕
              </button>
            </div>
          ) : null}
          {note ? (
            <div className="pos-toast" role="status">
              <span>{note}</span>
              <button type="button" className="pos-toast__close" aria-label="Close message" onClick={() => setNote(null)}>
                ✕
              </button>
            </div>
          ) : null}
          <KotPrintStatus orderId={orderId} refreshKey={kotSends} fadeDoneAfterMs={4000} />
        </div>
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
                  disabled={busy || !menuLive}
                  onChange={(e) => setMenuQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      const first = filteredMenu.find((m) => !isUnavailable(m));
                      if (first) onTapAdd(first);
                    } else if (e.key === "Escape" && menuQuery) {
                      e.preventDefault();
                      setMenuQuery("");
                    } else if (e.key === "Escape" && nextOnCounter) {
                      e.preventDefault();
                      newCounterBill();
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
              {promotedCount > 0 ? (
                <button
                  type="button"
                  className={`quick-cat quick-cat--promo${menuCategory === PROMOTED ? " is-active" : ""}`}
                  aria-pressed={menuCategory === PROMOTED}
                  aria-label={`Promoted, ${promotedCount} ${promotedCount === 1 ? "item" : "items"}`}
                  disabled={busy || !menuLive}
                  onClick={() => pickCategory(PROMOTED)}
                >
                  Promoted
                  <span className="quick-cat__count" aria-hidden="true">
                    {promotedCount}
                  </span>
                </button>
              ) : null}
              {showTopChip ? (
                <button
                  type="button"
                  className={`quick-cat quick-cat--top${menuCategory === TOP_SELLERS ? " is-active" : ""}`}
                  aria-pressed={menuCategory === TOP_SELLERS}
                  disabled={busy || !menuLive}
                  onClick={() => pickCategory(TOP_SELLERS)}
                >
                  ★ Top sellers
                </button>
              ) : null}
              <button
                type="button"
                className={`quick-cat${menuCategory === "all" ? " is-active" : ""}`}
                aria-pressed={menuCategory === "all"}
                disabled={busy || !menuLive}
                onClick={() => pickCategory("all")}
              >
                All
              </button>
              {categoryChips.map((name) => (
                <button
                  key={name}
                  type="button"
                  className={`quick-cat${menuCategory === name ? " is-active" : ""}`}
                  aria-pressed={menuCategory === name}
                  disabled={busy || !menuLive}
                  onClick={() => pickCategory(name)}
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
                      const promoted = promo.promotedIds.has(item.id);
                      const choice = item.variants.length > 1 ? "Sizes" : item.modifier_groups?.length ? "Options" : null;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          className={`menu-row${unavailable ? " is-unavailable" : ""}${promoted ? " is-promoted" : ""}`}
                          disabled={busy || !menuLive || unavailable}
                          onClick={() => onTapAdd(item)}
                        >
                          {promoted ? (
                            <span className="menu-row__stack">
                              <span className="menu-row__promo">Promoted</span>
                              <span className="menu-row__name">{item.name}</span>
                            </span>
                          ) : (
                            <span className="menu-row__name">{item.name}</span>
                          )}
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
                  const promoted = promo.promotedIds.has(item.id);
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`menu-tile${unavailable ? " is-unavailable" : ""}${promoted ? " is-promoted" : ""}`}
                      disabled={busy || !menuLive || unavailable}
                      onClick={() => onTapAdd(item)}
                    >
                      {/* No letter placeholder: a dish with no photo (or a broken one) is just name + price. */}
                      <PosThumb className="menu-tile__img" src={item.image_url} fallback={null} />
                      {promoted ? <span className="menu-tile__promo">Promoted</span> : null}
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

          <section
            className={`panel quick-cart ticket-bill${editing ? " is-editing" : ""}`}
            id="ticket-check"
            aria-labelledby="ticket-check-title"
          >
            <div className="quick-cart__body">
              <div className="tb-head">
                <div className="tb-head__id">
                  <h2 id="ticket-check-title" ref={checkHeadingRef} tabIndex={-1}>
                    {isTakeaway ? seatLabel : `Table ${seatLabel}`}
                    {orderLate ? (
                      <span className="tb-late">Late · {orderAge}</span>
                    ) : orderAge ? (
                      <span className="tb-age">{orderAge}</span>
                    ) : null}
                  </h2>
                  <p className="tb-head__sub" title={headSub}>
                    {headSub}
                  </p>
                  {/* Parcel customer (takeaway-tokens.md § Parcel contact): a thin line, not a header
                      button, so Token / Parcel / Move keep their room. */}
                  {order && isTakeaway ? (
                    <div className="tb-contact">
                      <ParcelContactLine contact={order} />
                      {orderTypeLabel !== "Eat here" && (isOrderActive(order.status) || invoiceOpen) ? (
                        <button
                          type="button"
                          className="pc-edit"
                          disabled={busy}
                          onClick={() => setContactOpen(true)}
                          title="Customer name and phone — prints under the token"
                        >
                          {order.parcel_name || order.parcel_phone ? "Edit" : "+ Customer name / phone"}
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                </div>
                <div className="tb-head__tools">
                  <TokenBadge order={order} />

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
                  {canMove ? (
                    <button type="button" className="btn btn-ghost" disabled={busy || cutCount > 0} onClick={() => void openMoveSheet()}>
                      Move
                    </button>
                  ) : null}
                </div>
              </div>

              {/* No band above the bill (quick-bill.md § Edit items on a printed bill): a printed bill
                  opens Edit items itself; in Edit items the bill is Counter's editing slip. */}
              {editing && edit.estimate ? (
                <QuickReceipt
                  shopName={shopName}
                  meta={[editing.token, orderTypeLabel, order?.number || ""]}
                  editHead={{ onCancel: cancelTicketEdit }}
                  fixedLines={editing.lines}
                  fixedEdit={{
                    kept: edit.kept,
                    onStep: (key, dir) => setTicketEditRow(key, (line, kept) => stepKeep(kept, line.qty, dir)),
                    onAll: (key) => setTicketEditRow(key, (line, kept) => (kept === 0 ? line.qty : 0)),
                  }}
                  lines={editLines}
                  totals={edit.estimate.totals}
                  totalText={money(edit.estimate.totals.total)}
                  taxLabel={editing.pricesIncludeTax ? "GST (included)" : "GST"}
                  showTax={edit.estimate.exact}
                  money={money}
                  busy={busy}
                  onQty={(key, qty) => changeEditLines(setCartQty(editLines, key, qty))}
                />
              ) : (
                <TicketReceipt
                  shopName={shopName}
                  meta={[isTakeaway ? seatLabel : `Table ${seatLabel}`, orderTypeLabel, order?.number || ""]}
                  lines={order?.lines ?? []}
                  money={money}
                  showStatus={!noKitchen}
                  emptyText={order ? "No items yet — tap a dish to add it." : "Loading…"}
                  expandedId={expandedLineId}
                  onExpand={setExpandedLineId}
                  cuts={cutCounts}
                  renderActions={(line) => {
                    const onBill = lineHasInvoice(line);
                    const voided = line.status === "void";
                    const canVoid = !voided && !onBill && !closed;
                    const canDiscount = canDiscountLine(line);
                    const canEditNote = kitchenNotes !== null && !closed && line.status === "pending";
                    if (!canVoid && !canDiscount && !canEditNote) return null;
                    return (
                      <TicketLineActions
                        line={line}
                        canChangeQty={canVoid && !invoiceOpen}
                        canVoid={canVoid}
                        canDiscount={canDiscount}
                        canEditNote={canEditNote}
                        busy={busy}
                        cut={isSentLine(line) ? cutCounts[line.id] ?? 0 : null}
                        onCut={(count) => markCut(line, count)}
                        onQty={(next) => void changeLineQty(line.id, next)}
                        onVoid={() => openVoidSheet(line.id, nameWithModifiers(line.name_snapshot, line.modifiers))}
                        onDiscount={() => openDiscountSheet(line.id)}
                        onEditNote={() => setNoteLineId(line.id)}
                      />
                    );
                  }}
                  selectMode={selectMode}
                  isSelectable={(line) => line.status !== "void" && !lineHasInvoice(line)}
                  selectedIds={selectedIds}
                  onToggle={toggleLine}
                  selectDisabled={busy || invoiceOpen}
                  totals={slipTotals}
                  stamp={slipStamp}
                  billOpen={invoiceOpen}
                  busy={busy}
                  onOpen={billEditable ? () => void startTicketEdit() : undefined}
                />
              )}
              {!online && order?.lines.some((l) => l.status !== "pending" && l.status !== "void" && !lineHasInvoice(l)) ? (
                <p className="muted tb-hint">
                  Offline: items already sent to the kitchen can&apos;t be reduced or voided until you reconnect.
                </p>
              ) : null}
            </div>

            <div className="quick-cart__foot">
              {selectMode ? (
                <div className="tb-select" role="group" aria-label="Bill some items">
                  <span>Tick the items for this bill</span>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || !canBillSelection}
                    onClick={() => void openBillSelected()}
                    aria-keyshortcuts="F4"
                  >
                    Bill selected ({selectedIds.size}) <span className="kbd-hint" aria-hidden="true">F4</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy}
                    onClick={() => {
                      setSelectMode(false);
                      setSelectedIds(new Set());
                    }}
                  >
                    Cancel
                  </button>
                </div>
              ) : null}

              {cutCount > 0 && !editing ? (
                <div className="tb-cut" role="group" aria-label="Cancel sent items">
                  <p role="status">
                    <strong>Not cancelled yet:</strong> {cutText(cutting)}
                  </p>
                  <button type="button" className="btn tb-cut__send" disabled={busy} onClick={() => setCutSheetOpen(true)}>
                    {noKitchen ? "Cancel items" : "Send cancel to kitchen"} · {cutCount}
                  </button>
                  <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setCuts({})}>
                    Undo
                  </button>
                </div>
              ) : null}

              {canSendKitchen && !editing ? (
                <button
                  type="button"
                  className="btn tb-send"
                  disabled={busy}
                  onClick={() => void sendKitchen()}
                  aria-keyshortcuts="F2"
                >
                  Send to kitchen · {pendingCount} new <span className="kbd-hint" aria-hidden="true">F2</span>
                </button>
              ) : null}

              {showGiven && !paidBill && roleCanBill && cashTotal ? (
                <CashGiven total={cashTotal} value={given} disabled={busy} money={money} onChange={setGiven} />
              ) : null}

              {editing ? (
                <BillEditFields
                  edit={edit}
                  busy={busy}
                  money={(v) => money(v)}
                  emptyNote="That is every item. To cancel the whole bill: Cancel here, then More → Discard bill and Cancel ticket."
                  onInput={editTouched}
                  onPinEnter={() => void saveTicketEdit(true)}
                />
              ) : null}

              {paidBill ? (
                <div className="tb-paid" role="status">
                  <span className="tb-paid__mark" aria-hidden="true">
                    ✓
                  </span>
                  <span className="tb-paid__text">
                    <strong>Paid {money(paidBill.total)}</strong>
                    <small>
                      Bill {displayBillNumber(paidBill.number)}
                      {paidMethods ? ` · ${paidMethods}` : ""}
                      {givenChange ? ` · Return ${money(givenChange)}` : ""}
                    </small>
                  </span>
                  {roleCanBill ? (
                    <button
                      type="button"
                      className="qr-tile qr-tile--print tb-paid__print"
                      disabled={busy}
                      onClick={() => void reprintNow()}
                      aria-keyshortcuts="F4"
                    >
                      <TileIcon name="print" />
                      <span className="qr-tile__label">Print again</span>
                      <small>F4</small>
                    </button>
                  ) : null}
                </div>
              ) : !roleCanBill ? (
                <p className="muted tb-hint">{WAITER_NO_BILL}</p>
              ) : canCloseBill ? (
                <button
                  type="button"
                  className="btn btn-primary tb-close"
                  disabled={busy}
                  onClick={() => void closeBill()}
                  aria-keyshortcuts="F8"
                >
                  Paid in full · Close bill <span className="kbd-hint" aria-hidden="true">F8</span>
                </button>
              ) : (
                <div className="qr-tiles">
                  {editing ? (
                    <button
                      type="button"
                      className="qr-tile qr-tile--print"
                      disabled={busy || !editReady}
                      onClick={() => void saveTicketEdit(true)}
                      aria-keyshortcuts="F4"
                      title="Save the changes and print the bill again"
                    >
                      <TileIcon name="print" />
                      <span className="qr-tile__label">Print bill</span>
                      <small>updated · F4</small>
                    </button>
                  ) : (
                    <button
                      type="button"
                      className={`qr-tile ${invoice?.pre_bill_printed_at && invoiceOpen ? "qr-tile--reprint" : "qr-tile--print"}`}
                      disabled={busy || slipSending || !canTapPay}
                      onClick={() => void printNow()}
                      aria-keyshortcuts="F4"
                      title="Print the bill now; take the payment later"
                    >
                      <TileIcon name="print" />
                      <span className="qr-tile__label">{slipSending ? "Printing…" : printLabel}</span>
                      <small>pay later · F4</small>
                    </button>
                  )}
                  <button
                    type="button"
                    className="qr-tile qr-tile--cash qr-tile--pay"
                    disabled={busy || !canTapPay}
                    onClick={() => void payNow("cash")}
                    aria-keyshortcuts="F8"
                  >
                    <TileIcon name="cash" />
                    <span className="qr-tile__label">{busy ? "Saving…" : "Cash"}</span>
                    <small>{payText ? `${payText} · F8` : "F8"}</small>
                  </button>
                  <button
                    type="button"
                    className="qr-tile qr-tile--upi qr-tile--pay"
                    disabled={busy || !canTapPay}
                    onClick={() => void payNow("upi")}
                    aria-keyshortcuts="F9"
                  >
                    <TileIcon name="upi" />
                    <span className="qr-tile__label">UPI</span>
                    <small>{payText ? `${payText} · F9` : "F9"}</small>
                  </button>
                </div>
              )}

              {invoiceOpen && invoice ? (
                <>
                  <BillNoChargeButton
                    invoice={invoice}
                    disabled={busy}
                    hideTrigger
                    openRequest={ncRequest}
                    onDone={() => void onBillNoChargeDone()}
                  />
                  <BuyerDetailsButton
                    invoice={invoice}
                    disabled={!canPay}
                    hideTrigger
                    openRequest={buyerRequest}
                    onUpdated={setInvoice}
                  />
                </>
              ) : null}

              <div className="quick-actions quick-actions--qb">
                {editing ? (
                  <>
                    <button type="button" className="btn btn-ghost" disabled={busy || !editReady} onClick={() => void payNow("card")}>
                      Card
                    </button>
                    <button
                      type="button"
                      className={`btn btn-ghost${showGiven ? " is-active" : ""}`}
                      aria-expanded={showGiven}
                      disabled={!editReady}
                      onClick={() => setShowGiven((v) => !v)}
                    >
                      Cash given…
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy || !editReady}
                      onClick={() => void saveTicketEdit(false)}
                      title="Save the changes without printing"
                    >
                      Save only
                    </button>
                  </>
                ) : roleCanBill && !paidBill ? (
                  <>
                    <button type="button" className="btn btn-ghost" disabled={busy || !canTapPay} onClick={() => void payNow("card")}>
                      Card
                    </button>
                    <button
                      type="button"
                      className={`btn btn-ghost${panelTool === "split" ? " is-active" : ""}`}
                      disabled={busy || !canTapPay}
                      onClick={() => void openTool("split")}
                      aria-keyshortcuts="F7"
                      title="Part cash, the rest on UPI or card (F7)"
                    >
                      Split pay
                    </button>
                    <button
                      type="button"
                      className={`btn btn-ghost${showGiven ? " is-active" : ""}`}
                      aria-expanded={showGiven}
                      disabled={!canTapPay}
                      onClick={() => setShowGiven((v) => !v)}
                    >
                      Cash given…
                    </button>
                    <button
                      type="button"
                      className={`btn btn-ghost${panelTool === "discount" ? " is-active" : ""}`}
                      disabled={busy || !canTapPay}
                      onClick={() => void openTool("discount")}
                      aria-keyshortcuts="F6"
                      title="Discount, service charge, no charge or business details on this bill (F6)"
                    >
                      Discount
                    </button>
                  </>
                ) : null}
                {nextOnCounter ? (
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy}
                    onClick={() => newCounterBill()}
                    aria-keyshortcuts="Escape"
                    title="Next customer on Counter (or tap an item)"
                  >
                    New bill <span className="kbd-hint" aria-hidden="true">Esc</span>
                  </button>
                ) : null}
                {editing ? null : <MoreMenu disabled={busy || cutCount > 0 || !order || moreItems.length === 0} items={moreItems} />}
              </div>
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
            <small>{invoice ? `Due ${money(amountDue)}` : payText || money(lineTotal)}</small>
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
          {/* Phones hide the Cash / UPI tiles (as on Quick bill): the dock carries them. */}
          {canTapPay && !canSendKitchen && !canCloseBill ? (
            <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void payNow("upi")}>
              UPI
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
          promote={
            isManagerRole(session.user?.role)
              ? { promotion: promo.promotionOf(pickItem), onChange: (next) => promo.setPromoted(pickItem.id, next) }
              : null
          }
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
      {cutSheetOpen && cutting.length > 0 ? (
        <ReasonSheet
          title={`Cancel ${cutCount} item${cutCount === 1 ? "" : "s"}?`}
          reasons={VOID_REASONS}
          confirmLabel={noKitchen ? "Cancel items" : "Send cancel"}
          danger
          busy={busy}
          error={error}
          onConfirm={(reason) => void confirmCuts(reason)}
          onCancel={() => setCutSheetOpen(false)}
        >
          {cutText(cutting)}. {noKitchen ? "" : "The kitchen gets one cancel slip. "}A manager PIN may be needed.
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
      {contactOpen && order ? (
        <ParcelContactSheet
          order={order}
          onClose={() => setContactOpen(false)}
          onSaved={(saved, message) => {
            changeSeq.current += 1; // drop a background refresh that started before the save
            setOrder((prev) => (prev ? { ...prev, parcel_name: saved.parcel_name, parcel_phone: saved.parcel_phone } : saved));
            setContactOpen(false);
            setNote(message);
          }}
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
      {slipsOpen && order ? (
        <KitchenSlipsSheet
          orderId={order.id}
          title={isTakeaway ? seatLabel : `Table ${seatLabel}`}
          onPrinted={() => setKotSends((n) => n + 1)}
          onClose={() => setSlipsOpen(false)}
        />
      ) : null}
      {panelTool === "split" && invoiceOpen && invoice ? (
        <BillToolSheet
          title="Split pay"
          summary={amountPaid > 0 ? `Paid ${money(amountPaid)} · due ${money(amountDue)}` : `Due ${money(amountDue)}`}
          busy={busy}
          onClose={() => setPanelTool(null)}
        >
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
          {amountDue > 0 ? (
            <div className="tb-tool__row">
              <div className="field">
                <label htmlFor="pay-amount">Amount</label>
                <input
                  id="pay-amount"
                  inputMode="decimal"
                  value={payAmount}
                  onChange={(e) => setPayAmount(e.target.value)}
                  placeholder={amountDue.toFixed(2)}
                  disabled={busy || !canPay}
                />
              </div>
              {payMethod === "upi" ? (
                <div className="field">
                  <label htmlFor="upi-ref">UPI ref (optional)</label>
                  <input
                    id="upi-ref"
                    value={upiRef}
                    onChange={(e) => setUpiRef(e.target.value)}
                    placeholder="Txn id / last 4"
                    disabled={busy || !canPay}
                  />
                </div>
              ) : null}
              <button type="button" className="btn btn-secondary" disabled={busy || !canPay} onClick={() => void addPayment()}>
                Add {payMethod.toUpperCase()} part
              </button>
            </div>
          ) : (
            <p className="muted">Paid in full — tap Done, then Close bill.</p>
          )}
          {(invoice.payments || []).length > 0 ? (
            <ul className="lines tb-payments">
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
        </BillToolSheet>
      ) : null}
      {panelTool === "discount" && invoiceOpen && invoice ? (
        <BillToolSheet
          title="Discount / service"
          summary={`Bill total ${money(invoice.total)}`}
          busy={busy}
          onClose={() => setPanelTool(null)}
        >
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
        </BillToolSheet>
      ) : null}
      {helpOpen ? <ShortcutHelp onClose={() => setHelpOpen(false)} /> : null}
    </div>
  );
}

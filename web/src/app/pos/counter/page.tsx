"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent, type PointerEvent } from "react";

import { AddItemSheet, SINGLE_QTY_KEY } from "@/components/pos/AddItemSheet";
import { BillStrip } from "@/components/pos/BillStrip";
import { MoreMenu, TileIcon } from "@/components/pos/BillPanelBits";
import { CashGiven } from "@/components/pos/CashGiven";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PosThumb } from "@/components/pos/PosThumb";
import { PosTopBar } from "@/components/pos/PosTopBar";
import { QuickDiscountSheet } from "@/components/pos/QuickDiscountSheet";
import { QuickReceipt } from "@/components/pos/QuickReceipt";
import { VOID_REASONS } from "@/components/pos/ReasonSheet";
import { ShortcutHelp } from "@/components/pos/ShortcutHelp";
import { SplitPaySheet } from "@/components/pos/SplitPaySheet";
import { SettleSheet, UnpaidBillsMenu, unpaidBillTitle } from "@/components/pos/UnpaidBills";
import { applyAvailability, isUnavailable, unavailableItemId } from "@/lib/menuAvailability";
import {
  APPROVAL_HEADER,
  isApprovalCancelled,
  promptManagerApproval,
  requestManagerApproval,
  withManagerApproval,
} from "@/lib/managerApproval";
import { formatCurrency, moneyUnits, unitsToMoney } from "@/lib/money";
import { api, ApiError } from "@/lib/pos/api";
import { LINE_DISCOUNT_OFFLINE_MESSAGE } from "@/lib/pos/lineDiscounts";
import { getMenuBundle, menuSnapshot, type MenuBundle } from "@/lib/pos/menuStore";
import { loadCache } from "@/lib/pos/offline/cache";
import { newClientUuid } from "@/lib/pos/offline/outbox";
import {
  addToCart,
  buildQuickSaleBody,
  cartCount,
  cartEntryForItem,
  cartEntryFromSheet,
  changeDue,
  changedTotal,
  compactPriceText,
  estimateQuickTotal,
  groupMenuRows,
  prefersMenuList,
  quickDiscountShort,
  searchMenu,
  quickAddNeedsSheet,
  posHomePath,
  roleCanBill,
  splitLabel,
  QUICK_TAKEAWAY_LABEL,
  setCartQty,
  type QuickCartLine,
  type QuickDiscount,
  type QuickPayMethod,
  type QuickSaleAction,
  type QuickSplit,
  type QuickTaxContext,
  type QuickTotals,
} from "@/lib/pos/quickBill";
import { preBillStamp, usePreBillSlip, type PreBillSlip, type SlipStampTone } from "@/lib/pos/preBillSlip";
import {
  postQuickEdit,
  postQuickSale,
  preBillJobId,
  printOnBillPrinter,
  settleBill,
  type UnpaidBill,
} from "@/lib/pos/quickSale";
import {
  billDiscount,
  billRowToLine,
  keptQty,
  removedCount,
  removedValue,
  removeNeedsPin,
  removeRows,
  remainingLines,
  stepKeep,
  wouldEmptyBill,
  type BillRow,
  type KeepMap,
  type RemovableLine,
} from "@/lib/pos/removeItems";
import type { CatalogCategory, Invoice, KitchenNote, MenuItem, Order } from "@/lib/pos/types";
import { openingCategory, TOP_SELLERS, useTopSellers } from "@/lib/pos/topSellers";
import { useUnpaidBills } from "@/lib/pos/unpaidBills";
import { usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";
import { QUICK_KEYS, QUICK_SHORTCUT_HELP, useShortcuts } from "@/lib/ui/shortcuts";
import { isOnline } from "@/lib/ui/useOnline";

/** A press this long on a tile opens the add-item sheet (qty, size, options, note). */
const LONG_PRESS_MS = 500;
/** Shop switches the total depends on, kept per device so the total still works offline. */
const SETTINGS_CACHE_KEY = "meelmate.pos.quick_settings";

type ShopSettings = QuickTaxContext & {
  waiters_can_bill?: boolean;
  /** Manager PIN switch: a cashier types a PIN to take items off (manager-approval.md). */
  manager_pin_required?: boolean;
  /** Shop name at the top of the receipt preview. */
  name?: string;
};

/** The cart as it was sold with Print bill: the panel shows it as the printed slip. */
type PrintedSnapshot = {
  lines: QuickCartLine[];
  totals: QuickTotals;
  parcel: boolean;
  /** The total came from a 409 (prices changed): the device's GST split is stale. */
  serverTotal: boolean;
  printedAt: number;
  /** false: items were added and paid at once, so the updated bill was not printed. */
  printed?: boolean;
  /** The pre-bill slip queued for the print app (`meta.pre_bill_job_id`): null = nothing was
   * queued (no bill printer), undefined = not known (an older server). */
  jobId?: string | null;
  /** "Discount 10% · Regular customer" when the bill carries a discount. */
  discountLabel?: string;
};

/** Edit items mode (quick-bill.md § Edit items on a printed bill): the open bill being changed. */
type EditTarget = {
  invoiceId: string;
  orderId: string;
  /** "Token 3" (or the order label) for the slip and the band. */
  token: string;
  title: string;
  takeaway: boolean;
  /** Rows on the bill: − / + / bin lower them (`editKeep`), menu taps add new ones (the cart). */
  lines: RemovableLine[];
  total: string;
  currency: string;
  /** The bill charges packing (`packing_applied`) / prices include GST: the estimate follows it. */
  packing: boolean;
  pricesIncludeTax: boolean;
  /** Bill of supply (no GST to move) and the bill's own discount, for the estimate. */
  billOfSupply: boolean;
  discount: QuickDiscount | null;
};

type LastSale = {
  action: Exclude<QuickSaleAction, "hold">;
  method: QuickPayMethod | null;
  total: string;
  currency: string;
  change: string | null;
  invoice: Invoice | null;
  order: Order | null;
  /** Queued offline: no number / print until it syncs. */
  offline: boolean;
  /** Pay-later bill that was just paid from Unpaid bills. */
  settledTitle?: string;
  /** Print bill (online): the bill as printed, for the "waiting for payment" panel. */
  snapshot?: PrintedSnapshot;
  /** Paid without a second print: the guest has the pre-bill (`meta.bill_print_skipped`). */
  printSkipped?: boolean;
  /** Split pay: "Cash ₹500.00 + UPI ₹237.10" instead of one method. */
  split?: string;
};

/** Who the Split pay sheet pays: the cart, the printed bill, the add-items bill or an unpaid bill. */
type SplitTarget = "cart" | "printed" | "editing" | UnpaidBill;

const METHOD_LABEL: Record<QuickPayMethod, string> = { cash: "Cash", upi: "UPI", card: "Card" };

function readSettingsCache(): ShopSettings | null {
  try {
    const raw = window.localStorage.getItem(SETTINGS_CACHE_KEY);
    return raw ? (JSON.parse(raw) as ShopSettings) : null;
  } catch {
    return null;
  }
}

function writeSettingsCache(s: ShopSettings) {
  try {
    window.localStorage.setItem(SETTINGS_CACHE_KEY, JSON.stringify(s));
  } catch {
    /* per-device convenience only */
  }
}

/** The shop switches the total depends on, from the menu bundle's `/tenant/settings/`. */
function bundleSettings(bundle: MenuBundle): ShopSettings | null {
  const prefs = bundle.prefs;
  if (!prefs) return null;
  return {
    currency_code: prefs.currency_code || bundle.items[0]?.currency_code || "INR",
    tax_regime: prefs.tax_regime as ShopSettings["tax_regime"],
    prices_include_tax: !!prefs.prices_include_tax,
    packing_charge_enabled: !!prefs.packing_charge_enabled,
    waiters_can_bill: prefs.waiters_can_bill !== false,
    manager_pin_required: prefs.manager_pin_required,
    name: prefs.name || undefined,
  };
}

function tokenText(order: Pick<Order, "token_number" | "token_label"> | null | undefined): string | null {
  if (!order) return null;
  if (order.token_label) return order.token_label;
  return order.token_number ? `Token ${order.token_number}` : null;
}

export default function QuickBillPage() {
  const router = useRouter();
  const session = usePosSession();
  // The POS layout's gate already checked the POS app is on (plan-modules.md § UI gating).
  const shop = usePosFeatures();

  // A switch from a ticket starts with the menu it already had (quick-bill.md § Switching screens).
  const [menu, setMenu] = useState<MenuItem[]>(() => menuSnapshot()?.items ?? []);
  const [categories, setCategories] = useState<CatalogCategory[]>(() => menuSnapshot()?.categories ?? []);
  const [kitchenNotes, setKitchenNotes] = useState<KitchenNote[] | null>(() => menuSnapshot()?.notes ?? null);
  const [settings, setSettings] = useState<ShopSettings | null>(() => {
    const kept = menuSnapshot();
    return kept ? bundleSettings(kept) : null;
  });
  const [loaded, setLoaded] = useState(() => menuSnapshot() !== null);

  const [category, setCategory] = useState(openingCategory);
  /** The cashier picked a chip: the first top-sellers load no longer switches to it. */
  const categoryPicked = useRef(false);
  const [query, setQuery] = useState("");
  const [cart, setCart] = useState<QuickCartLine[]>([]);
  const [parcel, setParcel] = useState(false);
  const [given, setGiven] = useState("");
  /** 409 total_changed: the server's total for this exact cart (cleared on any cart change). */
  const [serverTotal, setServerTotal] = useState<string | null>(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastSale, setLastSale] = useState<LastSale | null>(null);
  const [clearAsk, setClearAsk] = useState(false);
  /** "Cash given…" row (display only), folded away until asked for. */
  const [showGiven, setShowGiven] = useState(false);
  /** The preview's clock renders after mount only (server and device times differ). */
  const [mounted, setMounted] = useState(false);
  const [editing, setEditing] = useState<EditTarget | null>(null);
  /** Edit items: what stays of each bill row (invoice line id → qty), the reason and PIN. */
  const [editKeep, setEditKeep] = useState<KeepMap>({});
  const [editReason, setEditReason] = useState("");
  const [editPin, setEditPin] = useState("");
  const editReasonRef = useRef<HTMLInputElement>(null);
  const editPinRef = useRef<HTMLInputElement>(null);
  /** "Bill sent to the printer." after Print / Reprint on request; clears itself. */
  const [printNote, setPrintNote] = useState<string | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);

  const [pickItem, setPickItem] = useState<MenuItem | null>(null);
  const [pickQtys, setPickQtys] = useState<Record<string, number>>({});

  const [settling, setSettling] = useState<UnpaidBill | null>(null);
  const [settleError, setSettleError] = useState<string | null>(null);
  /** `?settle=<bill id>`: a ticket's Unpaid button picked this bill (opened once the list has it). */
  const settleAsk = useRef<string | null>(null);
  /** `?add=<menu item id>`: a menu tap on a paid Counter ticket — the next bill starts with it. */
  const addAsk = useRef<string | null>(null);

  /** Bill discount on the cart (quick-bill.md § Discount and split pay); clears with the cart. */
  const [discount, setDiscount] = useState<QuickDiscount | null>(null);
  const [discountOpen, setDiscountOpen] = useState(false);
  const [discountBusy, setDiscountBusy] = useState(false);
  const [discountError, setDiscountError] = useState<string | null>(null);
  /** The manager's approval for `discount`, bound to the sale key it was given for. */
  const discountApproval = useRef<{ key: string; token: string } | null>(null);
  const [splitFor, setSplitFor] = useState<SplitTarget | null>(null);
  /** Open as ticket with a discount set: it is not carried over, so ask first. */
  const [ticketAsk, setTicketAsk] = useState(false);

  /** One key per sale attempt: a retry of the same cart can never sell twice. */
  const saleKey = useRef<string | null>(null);
  /** A request went out with `saleKey`: a changed cart then needs a new key. Until then the
   * key (and a discount approval bound to it) survives cart edits. */
  const saleKeySent = useRef(false);
  const settleKey = useRef<{ id: string; key: string } | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const longPress = useRef<{ timer: number | null; fired: boolean }>({ timer: null, fired: false });

  const role = session.user?.role ?? null;
  const canBill = roleCanBill(role, settings?.waiters_can_bill !== false);
  const currency = settings?.currency_code || menu[0]?.currency_code || "INR";
  const money = useCallback(
    (v: string | number | null | undefined, cur?: string) => formatCurrency(v, cur || currency),
    [currency],
  );

  // ---- load -------------------------------------------------------------------------

  const load = useCallback(async () => {
    try {
      // The kept menu while fresh (a switch from a ticket), else the server's; shared with the
      // ticket so neither asks again right after the other (quick-bill.md § Switching screens).
      const bundle = await getMenuBundle();
      setMenu(bundle.items);
      setCategories(bundle.categories);
      const s = bundleSettings(bundle);
      if (s) {
        setSettings(s);
        writeSettingsCache(s);
      } else {
        setSettings((prev) => prev ?? readSettingsCache());
      }
      setKitchenNotes(bundle.notes);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      const cached = await loadCache();
      setSettings((prev) => prev ?? readSettingsCache());
      if (cached?.menu_items?.length) {
        setMenu((prev) => (prev.length ? prev : cached.menu_items));
        setKitchenNotes((prev) => prev ?? cached.kitchen_notes ?? null);
        setError("Offline — menu from this device. Sales are saved and sync when you're back online.");
      } else {
        setError(err instanceof ApiError ? err.message : "Could not load the menu");
      }
    } finally {
      setLoaded(true);
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/pos/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  useEffect(() => {
    if (!printNote) return;
    const t = window.setTimeout(() => setPrintNote(null), 4000);
    return () => window.clearTimeout(t);
  }, [printNote]);

  useEffect(() => {
    setMounted(true);
    const params = new URLSearchParams(window.location.search);
    // Floor's New takeaway opens /pos/counter?takeaway=1 (quick-bill.md "Cart").
    if (params.get("takeaway") === "1") setParcel(true);
    // A ticket's Unpaid button sends the bill it picked (quick-bill.md § Unpaid bills).
    settleAsk.current = params.get("settle");
    // A paid Counter ticket's menu tap (quick-bill.md § Unpaid bills, `?add=`).
    addAsk.current = params.get("add");
    if (params.has("takeaway") || params.has("settle") || params.has("add")) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  // A role that can't bill has nothing to do here (quick-bill.md § Opening): Floor, or Open
  // orders in a shop without Tables.
  const hasTables = shop.features ? shop.has("tables.floor") : null;
  useEffect(() => {
    if (!session.ready || !settings || !role) return;
    if (!roleCanBill(role, settings.waiters_can_bill !== false)) {
      router.replace(posHomePath({ canBill: false, hasTables, saved: null }));
    }
  }, [hasTables, role, router, session.ready, settings]);

  const {
    bills: unpaid,
    loaded: unpaidLoaded,
    now,
    refresh: refreshUnpaid,
    drop: dropUnpaid,
  } = useUnpaidBills(session.ready && !!session.token && canBill);

  /**
   * The Print bill slip (quick-bill.md § Pre-bill slip): the stamp says PRINTED only when the
   * print app answered printed; PRINTING… till then, amber NOT PRINTED when it failed.
   */
  const slipSale =
    lastSale?.action === "bill" && lastSale.invoice && lastSale.order && lastSale.snapshot && !lastSale.offline
      ? lastSale
      : null;
  const billSlip = usePreBillSlip({
    orderId: slipSale?.order?.id ?? "",
    invoiceId: slipSale?.invoice?.id ?? null,
    enabled: session.ready && !!session.token,
    onDone: () => void refreshUnpaid(),
  });

  // `?settle=<id>`: open that bill's payment once the list has it; gone (paid meanwhile) → nothing.
  useEffect(() => {
    const id = settleAsk.current;
    if (!id) return;
    const bill = unpaid.find((b) => b.id === id);
    if (bill) {
      settleAsk.current = null;
      setSettleError(null);
      setSettling(bill);
    } else if (unpaidLoaded) {
      settleAsk.current = null;
    }
  }, [unpaid, unpaidLoaded]);

  // ---- cart -------------------------------------------------------------------------

  /** A new sale attempt: a fresh key once the old one was sent (see `saleKeySent`). */
  function newAttempt() {
    setServerTotal(null);
    if (saleKeySent.current) {
      saleKey.current = null;
      saleKeySent.current = false;
    }
  }

  /** The key this cart's sale goes out with (made on first need, e.g. for a discount PIN). */
  function currentSaleKey(): string {
    if (!saleKey.current) saleKey.current = newClientUuid();
    return saleKey.current;
  }

  function changeCart(next: QuickCartLine[]) {
    setCart(next);
    newAttempt();
    setError(null);
    if (next.length === 0) clearDiscount();
  }

  /** Eat here / parcel changes the body (packing), so it is a new sale attempt too. */
  function changeParcel(next: boolean) {
    setParcel(next);
    newAttempt();
  }

  function clearDiscount() {
    setDiscount(null);
    discountApproval.current = null;
  }

  // Tax (GST) switch off → no GST on the bill, so none in the device's estimate either.
  const taxEnabled = shop.features ? shop.has("settings.tax") : undefined;
  const taxCtx = useMemo<QuickTaxContext>(
    () => ({ ...(settings ?? { currency_code: currency }), tax_enabled: taxEnabled }),
    [settings, currency, taxEnabled],
  );
  const localTotals = useMemo(
    () => estimateQuickTotal(cart, taxCtx, { parcel, discount }),
    [cart, taxCtx, parcel, discount],
  );
  const selfApproves = role === "owner" || role === "manager";
  const discountLabel = discount ? `Discount ${quickDiscountShort(discount, money)} · ${discount.reason}` : undefined;
  const total = serverTotal ?? localTotals.total;
  const count = cartCount(cart);

  /**
   * Edit mode: the bill's total moved by what the device works out for the change (rows lowered
   * or removed, new rows added), with the bill's own packing / GST-inclusive / discount. `exact`:
   * the device's figure matched the bill before, so its GST line can be shown.
   */
  const editEstimate = useMemo(() => {
    if (!editing) return null;
    const ctx: QuickTaxContext = {
      ...(settings ?? { currency_code: editing.currency }),
      tax_enabled: editing.billOfSupply ? false : taxEnabled,
      currency_code: editing.currency,
      prices_include_tax: editing.pricesIncludeTax,
      packing_charge_enabled: editing.packing,
    };
    const opts = { parcel: editing.packing, discount: editing.discount };
    const before = estimateQuickTotal(editing.lines, ctx, opts);
    const stay = remainingLines(editing.lines, editKeep);
    const after = estimateQuickTotal([...stay, ...cart], ctx, opts);
    const exact = moneyUnits(before.total) === moneyUnits(editing.total);
    const totalUnits = moneyUnits(editing.total) + moneyUnits(after.total) - moneyUnits(before.total);
    return { stay, totals: { ...after, total: unitsToMoney(totalUnits) }, exact };
  }, [editing, editKeep, cart, settings, taxEnabled]);
  const editTotals = editEstimate?.totals ?? null;
  const editRemove = editing ? removeRows(editing.lines, editKeep) : [];
  const editChanged = cart.length > 0 || editRemove.length > 0;
  /** Every bill row off and nothing new: the server refuses it (cancel on the ticket instead). */
  const editEmpty = !!editing && cart.length === 0 && wouldEmptyBill(editing.lines, editKeep);
  const editNeedsPin = editRemove.length > 0 && removeNeedsPin(selfApproves, settings);
  /** By invoice line key (`bill:<id>`), for the slip's − / + / bin. */
  const editKept = useMemo(() => {
    const kept: Record<string, number> = {};
    for (const line of editing?.lines ?? []) kept[line.key] = keptQty(line, editKeep);
    return kept;
  }, [editing, editKeep]);
  const qtyByItem = useMemo(() => {
    const m = new Map<string, number>();
    for (const l of cart) m.set(l.menu_item_id, (m.get(l.menu_item_id) ?? 0) + l.qty);
    return m;
  }, [cart]);

  function addItem(item: MenuItem) {
    if (busy || isUnavailable(item)) return;
    if (quickAddNeedsSheet(item)) {
      openSheet(item);
      return;
    }
    changeCart(addToCart(cart, cartEntryForItem(item)));
  }

  // `?add=<id>`: once the menu is in, the item goes in as its own tap would (gone → nothing).
  // (Next's bundled React has no useEffectEvent: the latest addItem is read through a ref.)
  const addItemRef = useRef(addItem);
  useEffect(() => {
    addItemRef.current = addItem;
  });
  useEffect(() => {
    const id = addAsk.current;
    if (!id || !loaded) return;
    addAsk.current = null;
    const item = menu.find((m) => m.id === id);
    if (item) addItemRef.current(item);
  }, [loaded, menu]);

  function openSheet(item: MenuItem) {
    if (busy || isUnavailable(item)) return;
    setError(null);
    setPickItem(item);
    if (item.variants.length > 1) {
      setPickQtys(Object.fromEntries(item.variants.map((v) => [v.id, 0])));
    } else {
      setPickQtys({ [SINGLE_QTY_KEY]: 1 });
    }
  }

  function confirmSheet(optionIds: string[], kitchenNote: string) {
    const item = pickItem;
    if (!item) return;
    let next = cart;
    if (item.variants.length > 1) {
      for (const v of item.variants) {
        const q = pickQtys[v.id] ?? 0;
        if (q > 0) next = addToCart(next, cartEntryFromSheet(item, v.id, optionIds, kitchenNote), q);
      }
      if (next === cart) {
        setError("Set quantity on at least one size");
        return;
      }
    } else {
      const q = Math.max(1, pickQtys[SINGLE_QTY_KEY] ?? 1);
      next = addToCart(next, cartEntryFromSheet(item, item.variants[0]?.id ?? null, optionIds, kitchenNote), q);
    }
    changeCart(next);
    setPickItem(null);
    setPickQtys({});
  }

  // Long-press / right-click on a tile opens the sheet; the click that ends a long press is eaten.
  function pressStart(item: MenuItem) {
    pressCancel();
    longPress.current.fired = false;
    longPress.current.timer = window.setTimeout(() => {
      longPress.current.fired = true;
      longPress.current.timer = null;
      openSheet(item);
    }, LONG_PRESS_MS);
  }

  function pressCancel() {
    if (longPress.current.timer != null) window.clearTimeout(longPress.current.timer);
    longPress.current.timer = null;
  }

  function tileClick(item: MenuItem) {
    if (longPress.current.fired) {
      longPress.current.fired = false;
      return;
    }
    addItem(item);
  }

  // ---- sell -------------------------------------------------------------------------

  function markUnavailableFrom(err: unknown) {
    const id = unavailableItemId(err);
    if (id) setMenu((prev) => applyAvailability(prev, [id], false));
  }

  async function sell(action: QuickSaleAction, method?: QuickPayMethod, split?: QuickSplit) {
    if (busy || cart.length === 0) return;
    if (action !== "hold" && !canBill) {
      setError("Your role can't take payments in this shop. Ask a cashier or manager.");
      return;
    }
    const key = currentSaleKey();
    const shownTotal = total;
    const change = action === "pay" && method === "cash" && !split ? changeDue(shownTotal, given) : null;
    const saleDiscount = action === "hold" ? null : discount;
    const snapshot: PrintedSnapshot = {
      lines: cart,
      totals: localTotals,
      parcel,
      serverTotal: serverTotal != null,
      printedAt: Date.now(),
      discountLabel,
    };
    const body = buildQuickSaleBody(cart, {
      clientUuid: key,
      action,
      method,
      split: action === "pay" ? split : null,
      discount: saleDiscount,
      expectedTotal: shownTotal,
      parcel,
    });
    setBusy(true);
    setError(null);
    saleKeySent.current = true;
    try {
      const res =
        saleDiscount && !selfApproves
          ? await withManagerApproval(
              "discount",
              // First try with the PIN given on Apply; expired / used → the PIN pad again, retry once.
              (headers) =>
                postQuickSale(
                  body,
                  Object.keys(headers).length
                    ? headers
                    : discountApproval.current?.key === key
                      ? { [APPROVAL_HEADER]: discountApproval.current.token }
                      : {},
                ),
              discountApprovalOptions(saleDiscount, key),
            )
          : await postQuickSale(body);
      const data = "queued" in res && res.queued ? null : res.data;
      const slipJob = "queued" in res && res.queued ? undefined : preBillJobId(res.meta);
      if (action === "hold") {
        if (data) router.push(`/pos/ticket/${data.order.id}`);
        return;
      }
      setLastSale({
        action: action as Exclude<QuickSaleAction, "hold">,
        method: action === "pay" && !split ? method ?? "cash" : null,
        total: data?.invoice?.total ?? shownTotal,
        currency: data?.invoice?.currency_code || currency,
        change,
        invoice: data?.invoice ?? null,
        order: data?.order ?? null,
        offline: !data,
        snapshot: action === "bill" && data?.invoice ? { ...snapshot, jobId: slipJob } : undefined,
        // "Print only when asked" (quick-bill.md § Printing when a bill is paid).
        printSkipped: "queued" in res && res.queued ? false : res.meta?.bill_print_skipped === true,
        split: split ? splitLabel(split, data?.invoice?.total ?? shownTotal, money) : undefined,
      });
      if (action === "bill" && data?.invoice && slipJob) billSlip.watch(slipJob, data.invoice.id);
      changeCart([]);
      setGiven("");
      setShowGiven(false);
      setParcel(false);
      if (action === "bill" && data) void refreshUnpaid();
      searchRef.current?.focus();
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      if (err instanceof ApiError && err.code === "total_changed") {
        const real = changedTotal(err.details);
        if (real) {
          setServerTotal(real);
          setError(`Total is now ${money(real)} (prices changed) — tell the customer, then tap again.`);
          return;
        }
      }
      markUnavailableFrom(err);
      const offline = err instanceof ApiError && (err.status === 0 || err.code === "network_error");
      if (action === "hold" && offline) {
        setError("You're offline — Open as ticket needs a connection. Use Cash / UPI, or try again online.");
        return;
      }
      if (saleDiscount && offline) {
        setError("You're offline — a discount needs a connection. Remove it to sell offline, or try again online.");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Sale failed — try again");
    } finally {
      setBusy(false);
    }
  }

  /** PIN pad binding for a cart discount (manager-approval.md: the sale's `client_uuid`). */
  function discountApprovalOptions(d: QuickDiscount, key: string) {
    return {
      objectType: "QuickSale",
      objectId: key,
      amount: d.value,
      amountUnit: d.type === "percent" ? ("percent" as const) : ("money" as const),
      title: "Manager approval: Bill discount",
      description: `${quickDiscountShort(d, money)} off · ${d.reason}`,
    };
  }

  /**
   * Discount sheet → Apply. An owner / manager just applies it; anyone else gets the PIN pad
   * now (the manager is at the counter), bound to this sale's key; the token goes with the sale.
   */
  async function applyDiscount(next: QuickDiscount) {
    if (discountBusy) return;
    if (!isOnline()) {
      setDiscountError(LINE_DISCOUNT_OFFLINE_MESSAGE);
      return;
    }
    if (selfApproves) {
      setDiscount(next);
      discountApproval.current = null;
      newAttempt();
      setDiscountOpen(false);
      return;
    }
    const key = currentSaleKey();
    setDiscountBusy(true);
    setDiscountError(null);
    try {
      const approval = await promptManagerApproval("discount", discountApprovalOptions(next, key));
      discountApproval.current = { key, token: approval.approval_token };
      setDiscount(next);
      setServerTotal(null);
      setDiscountOpen(false);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setDiscountError(err instanceof ApiError ? err.message : "Could not check the PIN — try again");
    } finally {
      setDiscountBusy(false);
    }
  }

  function removeDiscount() {
    clearDiscount();
    newAttempt();
    setDiscountOpen(false);
  }

  function openDiscount() {
    if (busy || editing || printedBill || cart.length === 0) return;
    setDiscountError(null);
    setDiscountOpen(true);
  }

  /** More → Open as ticket. A discount is not carried over to the ticket: ask first. */
  function openAsTicket() {
    if (busy || cart.length === 0) return;
    if (discount) {
      setTicketAsk(true);
      return;
    }
    void sell("hold");
  }

  /**
   * Pay what is due on an open bill and close it: a bill picked from Unpaid bills (the settle
   * sheet), or the bill just printed with Print bill (`fromPanel`, errors show on the page).
   */
  async function settle(method: QuickPayMethod, fromPanel?: UnpaidBill, split?: QuickSplit) {
    const bill = fromPanel ?? settling;
    if (!bill || busy) return;
    const showError = fromPanel ? setError : setSettleError;
    // A split is a different request body: its own key, so it never replays a one-method try.
    const attempt = `${bill.id}${split ? ":split" : ""}`;
    if (settleKey.current?.id !== attempt) settleKey.current = { id: attempt, key: newClientUuid() };
    const change = fromPanel && method === "cash" && !split ? changeDue(bill.amount_due, given) : null;
    setBusy(true);
    showError(null);
    try {
      const res = await settleBill({
        invoiceId: bill.id,
        method,
        split,
        expectedDue: bill.amount_due,
        clientUuid: settleKey.current.key,
      });
      const data = "queued" in res && res.queued ? null : res.data;
      setLastSale({
        action: "pay",
        method: split ? null : method,
        total: data?.total ?? bill.total,
        currency: bill.currency_code || currency,
        change,
        invoice: data,
        order: null,
        offline: !data,
        settledTitle: unpaidBillTitle(bill),
        printSkipped: "queued" in res && res.queued ? false : res.meta?.bill_print_skipped === true,
        split: split ? splitLabel(split, bill.amount_due, (v) => money(v, bill.currency_code)) : undefined,
      });
      if (fromPanel) {
        setGiven("");
        setShowGiven(false);
        searchRef.current?.focus();
      }
      setSettling(null);
      settleKey.current = null;
      dropUnpaid(bill.id);
      if (data) void refreshUnpaid();
    } catch (err) {
      if (err instanceof ApiError && err.code === "total_changed") {
        void refreshUnpaid();
        const real = changedTotal(err.details);
        if (fromPanel) {
          // Someone changed it on a ticket: pay it from Unpaid bills with the new amount.
          setLastSale(null);
          setError(`This bill changed — due is now ${real ? money(real, bill.currency_code) : "different"}. Pay it from Unpaid bills.`);
          return;
        }
        setSettling((prev) => (prev && real ? { ...prev, amount_due: real } : prev));
        setSettleError(`This bill changed — due is now ${real ? money(real, bill.currency_code) : "different"}. Tap again.`);
        return;
      }
      if (err instanceof ApiError && err.status === 409) {
        void refreshUnpaid();
      }
      showError(err instanceof ApiError ? err.message : "Payment failed — try again");
    } finally {
      setBusy(false);
    }
  }

  /**
   * The bill just printed with Print bill, while no new bill is started: the panel shows it
   * and Cash / UPI / Card settle it (quick-bill.md "After Print bill").
   */
  const printedBill: UnpaidBill | null =
    !editing && cart.length === 0 && lastSale?.action === "bill" && lastSale.invoice && lastSale.snapshot && !lastSale.offline
      ? {
          id: lastSale.invoice.id,
          number: lastSale.invoice.number,
          order_id: lastSale.order?.id ?? null,
          order_number: lastSale.order?.number ?? "",
          label: lastSale.order?.table_label ?? "",
          token_number: lastSale.order?.token_number ?? null,
          total: lastSale.total,
          amount_paid: "0.00",
          amount_due: lastSale.invoice.amount_due ?? lastSale.total,
          currency_code: lastSale.currency,
          created_at: new Date(lastSale.snapshot.printedAt).toISOString(),
        }
      : null;

  /** What Cash / UPI / Card take now: the printed bill on the panel, else the cart. */
  const payTotal = editing
    ? !editChanged || editEmpty
      ? null
      : editTotals?.total ?? null
    : printedBill
      ? printedBill.amount_due
      : cart.length === 0
        ? null
        : total;
  const canPay = payTotal != null;

  /**
   * Print on request: the bill printer (print app) gets the pre-bill / original; a shop without
   * one, or a bill already printed, goes to the receipt page (browser print / Reprint).
   */
  async function sendToPrinter(invoiceId: string, what: "bill" | "pre-bill") {
    setError(null);
    setPrintNote(null);
    try {
      const sent = await printOnBillPrinter(invoiceId);
      if (sent.kind === "pre_bill" && sent.print_job_id) {
        // The stamp follows the new slip: PRINTING… → PRINTED / NOT PRINTED.
        setLastSale((prev) =>
          prev?.snapshot && prev.invoice?.id === invoiceId
            ? { ...prev, snapshot: { ...prev.snapshot, jobId: sent.print_job_id } }
            : prev,
        );
        billSlip.watch(sent.print_job_id, invoiceId);
      }
      setPrintNote(what === "pre-bill" ? "Pre-bill sent to the printer." : "Bill sent to the printer.");
    } catch (err) {
      if (err instanceof ApiError && (err.code === "no_bill_printer" || err.code === "already_printed")) {
        router.push(`/pos/receipt/${invoiceId}`);
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not print — check your connection");
    }
  }

  /** Cash / UPI / Card (or a split): add + settle in add mode, settle the printed bill, else sell the cart. */
  function pay(method: QuickPayMethod, split?: QuickSplit) {
    if (editing) return editAndPay(method, split);
    if (printedBill) return settle(method, printedBill, split);
    return sell("pay", method, split);
  }

  /** Split pay sheet for what Cash / UPI would pay now (F7), or for an unpaid bill. */
  function openSplit(target?: UnpaidBill) {
    if (busy) return;
    if (target) {
      setSettleError(null);
      setSplitFor(target);
      return;
    }
    if (!canPay) return;
    setSplitFor(editing ? "editing" : printedBill ? "printed" : "cart");
  }

  /** Split pay sheet → Pay: the sheet closes; errors show where that payment's errors always do. */
  function paySplit(split: QuickSplit) {
    const target = splitFor;
    setSplitFor(null);
    if (target && typeof target === "object") void settle("cash", undefined, split);
    else void pay("cash", split);
  }

  /** Edit items on a printed bill: its rows come from the server (it may be an old bill). */
  async function startEditing(bill: UnpaidBill) {
    if (busy) return;
    if (!bill.order_id) {
      setError("This bill has no order — change it on the ticket.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const inv = await api<
        Invoice & { lines?: BillRow[]; packing_applied?: boolean; prices_include_tax?: boolean }
      >(`/billing/invoices/${bill.id}/`);
      if (inv.status !== "open") {
        setError("This bill was already paid or cancelled — start a new bill.");
        void refreshUnpaid();
        return;
      }
      setEditing({
        invoiceId: inv.id,
        orderId: bill.order_id,
        token: bill.token_number ? `Token ${bill.token_number}` : bill.label || bill.order_number || "Bill",
        title: unpaidBillTitle(bill),
        takeaway: bill.label === QUICK_TAKEAWAY_LABEL || !!inv.packing_applied,
        lines: (inv.lines ?? []).map(billRowToLine),
        total: inv.total,
        currency: inv.currency_code || bill.currency_code || currency,
        packing: !!inv.packing_applied,
        pricesIncludeTax: !!inv.prices_include_tax,
        billOfSupply: inv.document_type === "bill_of_supply",
        discount: billDiscount(inv),
      });
      resetEditInputs();
      setSettling(null);
      setSettleError(null);
      changeCart([]);
      setGiven("");
      setShowGiven(false);
      searchRef.current?.focus();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open the bill — check your connection");
    } finally {
      setBusy(false);
    }
  }

  function resetEditInputs() {
    setEditKeep({});
    setEditReason("");
    setEditPin("");
  }

  function cancelEditing() {
    setEditing(null);
    resetEditInputs();
    changeCart([]);
    setGiven("");
    setShowGiven(false);
  }

  /** − / + / bin on a bill row: what stays changes, so the save is a new attempt. */
  function setEditRow(key: string, next: (line: RemovableLine, kept: number) => number) {
    const line = editing?.lines.find((l) => l.key === key);
    if (!line || busy) return;
    setEditKeep((prev) => ({ ...prev, [line.invoiceLineId]: next(line, keptQty(line, prev)) }));
    newAttempt();
    setError(null);
  }

  /** Why the edit can't be saved yet (the field to fix gets the focus), or null. */
  function editProblem(): string | null {
    if (!editChanged) return "Tap menu items to add, or − to take off.";
    if (editEmpty) return "That is every item. To cancel the whole bill, open the ticket and cancel the order.";
    if (editRemove.length > 0 && editReason.trim().length < 3) {
      editReasonRef.current?.focus();
      return "Pick or type a reason for what comes off.";
    }
    if (editNeedsPin && !/^\d{4,6}$/.test(editPin)) {
      editPinRef.current?.focus();
      return "Ask a manager to type their PIN (4–6 digits).";
    }
    return null;
  }

  /**
   * Save the edit (`quick-edit`): new rows and rows taken off in one go; the panel then shows the
   * updated bill. A cashier's PIN is checked first (`/auth/manager-approval/`); a server that asks
   * anyway (the switch changed meanwhile) gets the keypad.
   */
  async function saveEdit(printPreBill: boolean): Promise<{ order: Order; invoice: Invoice } | null> {
    const target = editing;
    if (!target || !editEstimate || !editTotals || busy) return null;
    const problem = editProblem();
    if (problem) {
      setError(problem);
      return null;
    }
    const remove = editRemove;
    const value = removedValue(target.lines, editKeep);
    const taken = removedCount(target.lines, editKeep);
    const binding = { objectType: "Invoice", objectId: target.invoiceId, amount: value };
    const key = currentSaleKey();
    setBusy(true);
    setError(null);
    try {
      let pinHeaders: Record<string, string> = {};
      if (editNeedsPin) {
        try {
          const ok = await requestManagerApproval("remove_bill_items", editPin, "pos", binding);
          pinHeaders = { [APPROVAL_HEADER]: ok.approval_token };
        } catch (err) {
          setEditPin("");
          editPinRef.current?.focus();
          if (err instanceof ApiError && (err.status === 0 || err.code === "network_error")) {
            setError("You're offline — editing a bill needs a connection.");
          } else {
            const msg = err instanceof Error ? err.message : "";
            setError(/invalid_pin|incorrect manager pin/i.test(msg) || !msg ? "Wrong PIN. Try again." : msg);
          }
          return null;
        }
      }
      saleKeySent.current = true;
      const res = await withManagerApproval(
        "remove_bill_items",
        (headers) =>
          postQuickEdit({
            orderId: target.orderId,
            add: cart.length ? buildQuickSaleBody(cart, { clientUuid: key, action: "bill" }).lines : [],
            remove,
            reason: editReason.trim(),
            printPreBill,
            clientUuid: key,
            headers: { ...pinHeaders, ...headers },
          }),
        {
          title: "Edit items",
          description: `${target.title}: ${taken} item${taken === 1 ? "" : "s"} off (${money(value, target.currency)})`,
          ...binding,
        },
      );
      setLastSale({
        action: "bill",
        method: null,
        total: res.invoice.total,
        currency: res.invoice.currency_code || target.currency,
        change: null,
        invoice: res.invoice,
        order: res.order,
        offline: false,
        snapshot: {
          lines: [...editEstimate.stay, ...cart],
          totals: editTotals,
          parcel: target.takeaway,
          // Discounts on the bill: the device's GST split is only an estimate, so hide it.
          serverTotal: !editEstimate.exact || moneyUnits(editTotals.total) !== moneyUnits(res.invoice.total),
          printedAt: Date.now(),
          printed: printPreBill,
          jobId: printPreBill ? res.preBillJobId : undefined,
          discountLabel: target.discount
            ? `Discount ${quickDiscountShort(target.discount, money)} · ${target.discount.reason}`
            : undefined,
        },
      });
      setEditing(null);
      resetEditInputs();
      changeCart([]);
      if (printPreBill) {
        setGiven("");
        setShowGiven(false);
        if (res.preBillJobId) billSlip.watch(res.preBillJobId, res.invoice.id);
      }
      void refreshUnpaid();
      searchRef.current?.focus();
      return res;
    } catch (err) {
      if (isApprovalCancelled(err)) return null;
      if (err instanceof ApiError && (err.status === 0 || err.code === "network_error")) {
        setError("You're offline — editing a bill needs a connection.");
        return null;
      }
      // Refused: nothing was saved, so the next try is a new attempt (a new key).
      newAttempt();
      if (err instanceof ApiError && ["bill_not_open", "split_bill", "bill_changed"].includes(err.code)) {
        setEditing(null);
        resetEditInputs();
        void refreshUnpaid();
      }
      markUnavailableFrom(err);
      setError(err instanceof ApiError ? err.message : "Could not save the bill — try again");
      return null;
    } finally {
      setBusy(false);
    }
  }

  /** Save the edit and take the payment at once: no updated pre-bill, the tax invoice prints. */
  async function editAndPay(method: QuickPayMethod, split?: QuickSplit) {
    const res = await saveEdit(false);
    if (!res) return;
    await settle(method, {
      id: res.invoice.id,
      number: res.invoice.number,
      order_id: res.order.id,
      order_number: res.order.number,
      label: res.order.table_label,
      token_number: res.order.token_number ?? null,
      total: res.invoice.total,
      amount_paid: res.invoice.amount_paid ?? "0.00",
      amount_due: res.invoice.amount_due ?? res.invoice.total,
      currency_code: res.invoice.currency_code || currency,
      created_at: new Date().toISOString(),
    }, split);
  }

  useShortcuts(
    {
      [QUICK_KEYS.search]: () => {
        searchRef.current?.focus();
        searchRef.current?.select();
      },
      [QUICK_KEYS.help]: () => setHelpOpen(true),
      [QUICK_KEYS.helpAlt]: () => setHelpOpen(true),
      [QUICK_KEYS.cash]: () => void pay("cash"),
      [QUICK_KEYS.upi]: () => void pay("upi"),
      [QUICK_KEYS.printBill]: () => void (editing ? saveEdit(true) : sell("bill")),
      [QUICK_KEYS.keepUnpaid]: () => {
        if (editing) cancelEditing();
        else if (printedBill) setLastSale(null);
      },
      [QUICK_KEYS.takeaway]: () => {
        if (!editing && !printedBill && !busy) changeParcel(!parcel);
      },
      [QUICK_KEYS.discount]: openDiscount,
      [QUICK_KEYS.split]: () => openSplit(),
    },
    loaded,
  );

  // ---- view -------------------------------------------------------------------------

  const categoryChips = useMemo(() => {
    if (categories.length > 0) {
      const used = new Set(menu.map((m) => m.category_name));
      return categories.map((c) => c.name).filter((n) => used.has(n));
    }
    return Array.from(new Set(menu.map((m) => m.category_name).filter(Boolean))).sort();
  }, [categories, menu]);

  /** Menu list instead of photo cards when most items have no photo (quick-bill.md "Layout"). */
  const listLook = useMemo(() => prefersMenuList(menu), [menu]);

  /** Top sellers still on the menu, best first (shared with the ticket). */
  const { topItems, topRank, showTopChip } = useTopSellers(menu, session.ready && !!session.token);

  // Open on Top sellers once they're known, unless the cashier already picked a chip.
  useEffect(() => {
    if (showTopChip && !categoryPicked.current) setCategory(TOP_SELLERS);
    if (!showTopChip && category === TOP_SELLERS) setCategory("all");
  }, [showTopChip, category]);

  function pickCategory(next: string) {
    categoryPicked.current = true;
    setCategory(next);
  }

  // Search looks through the whole menu (short code, first letters, word, name); without it, the chip.
  const shownMenu = useMemo(() => {
    if (query.trim()) return searchMenu(menu, query, topRank);
    if (category === TOP_SELLERS) return topItems;
    if (category === "all") return menu;
    return menu.filter((item) => item.category_name === category);
  }, [menu, category, query, topItems, topRank]);

  /** Tap / hold / right-click on a menu card or row (same behaviour for both looks). */
  function itemPress(item: MenuItem, inCart: number) {
    return {
      type: "button" as const,
      disabled: busy || isUnavailable(item),
      "aria-label": `${item.name}, ${priceHint(item)}${inCart ? `, ${inCart} in bill` : ""}`,
      onClick: () => tileClick(item),
      onPointerDown: (e: PointerEvent) => {
        if (e.button === 0) pressStart(item);
      },
      onPointerUp: pressCancel,
      onPointerLeave: pressCancel,
      onPointerCancel: pressCancel,
      onContextMenu: (e: MouseEvent) => {
        e.preventDefault();
        pressCancel();
        openSheet(item);
      },
    };
  }

  function priceHint(item: MenuItem): string {
    if (item.variants.length === 0) return money(item.base_price);
    if (item.variants.length === 1) return money(item.variants[0].price);
    const prices = item.variants.map((v) => Number(v.price));
    const lo = Math.min(...prices);
    const hi = Math.max(...prices);
    return lo === hi ? money(lo) : `${money(lo)}–${money(hi)}`;
  }

  const empty = cart.length === 0;
  const totalText = money(total);
  const payTotalText = payTotal ? money(payTotal, editing?.currency ?? printedBill?.currency_code) : "";
  const shopName = settings?.name || session.slug || "Bill";
  const taxLabel = settings?.prices_include_tax ? "GST (included)" : "GST";

  return (
    <div className="app-shell app-shell--quick">
      <OfflineBanner />
      <PosTopBar
        onHelp={() => setHelpOpen(true)}
        onNote={setPrintNote}
        onError={setError}
      >
        <UnpaidBillsMenu
          bills={unpaid}
          now={now}
          disabled={busy}
          money={money}
          onPick={(b) => {
            setSettleError(null);
            setSettling(b);
          }}
        />
      </PosTopBar>
      <BillStrip
        active="counter"
        onTakeaway={() => {
          changeParcel(true);
          searchRef.current?.focus();
        }}
        onError={setError}
        onNote={setPrintNote}
      />

      <main className="main main--quick">
        {/* Edit items shows its errors next to the reason / PIN boxes instead. */}
        {error && !editing ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}

        <div className="quick-layout">
          <section className="panel quick-menu" aria-label="Menu">
            <div className="quick-menu__toolbar">
              <label className="ticket-search">
                <span className="sr-only">Search menu</span>
                <input
                  ref={searchRef}
                  type="search"
                  placeholder="Search items…  ( / )"
                  value={query}
                  autoComplete="off"
                  aria-keyshortcuts="/"
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      const first = shownMenu.find((m) => !isUnavailable(m));
                      if (first) {
                        addItem(first);
                        setQuery("");
                      }
                    } else if (e.key === "Escape" && query) {
                      e.preventDefault();
                      setQuery("");
                    } else if (e.key === "Escape" && editing) {
                      e.preventDefault();
                      cancelEditing();
                    } else if (e.key === "Escape" && printedBill) {
                      e.preventDefault();
                      setLastSale(null); // keep it unpaid, start the next bill
                    }
                  }}
                />
              </label>
            </div>
            <div className="quick-cats" role="group" aria-label="Categories">
              {showTopChip ? (
                <button
                  type="button"
                  className={`quick-cat quick-cat--top${category === TOP_SELLERS ? " is-active" : ""}`}
                  aria-pressed={category === TOP_SELLERS}
                  onClick={() => pickCategory(TOP_SELLERS)}
                >
                  ★ Top sellers
                </button>
              ) : null}
              <button
                type="button"
                className={`quick-cat${category === "all" ? " is-active" : ""}`}
                aria-pressed={category === "all"}
                onClick={() => pickCategory("all")}
              >
                All
              </button>
              {categoryChips.map((name) => (
                <button
                  key={name}
                  type="button"
                  className={`quick-cat${category === name ? " is-active" : ""}`}
                  aria-pressed={category === name}
                  onClick={() => pickCategory(name)}
                >
                  {name}
                </button>
              ))}
            </div>
            {!loaded ? (
              <p className="muted" role="status">
                Loading menu…
              </p>
            ) : menu.length === 0 ? (
              <p className="muted" role="status">
                No menu items yet. Add items in Admin → Menu.
              </p>
            ) : shownMenu.length === 0 ? (
              <p className="muted">No items match{query.trim() ? ` “${query.trim()}”` : ""}.</p>
            ) : (
              listLook ? (
                <div className="quick-list">
                  {(category === "all" && !query.trim()
                    ? groupMenuRows(shownMenu, categoryChips)
                    : [{ name: "", items: shownMenu }]
                  ).map((group) => (
                    <section key={group.name || "_rows"} className="quick-list__group" aria-label={group.name || undefined}>
                      {group.name ? <h3 className="quick-list__head">{group.name}</h3> : null}
                      {group.items.map((item) => {
                        const unavailable = isUnavailable(item);
                        const inCart = qtyByItem.get(item.id) ?? 0;
                        const choice = item.variants.length > 1 ? "Sizes" : quickAddNeedsSheet(item) ? "Options" : null;
                        return (
                          <button
                            key={item.id}
                            className={`menu-row${unavailable ? " is-unavailable" : ""}${inCart ? " is-in-cart" : ""}`}
                            {...itemPress(item, inCart)}
                          >
                            {inCart ? (
                              <span className="menu-row__qty" aria-hidden="true">
                                {inCart}
                              </span>
                            ) : null}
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
                  {shownMenu.map((item) => {
                    const unavailable = isUnavailable(item);
                    const inCart = qtyByItem.get(item.id) ?? 0;
                    // A price range already says "sizes"; Options tells a tap opens the sheet.
                    const options = item.variants.length <= 1 && quickAddNeedsSheet(item);
                    return (
                      <button
                        key={item.id}
                        className={`menu-tile${unavailable ? " is-unavailable" : ""}${inCart ? " is-in-cart" : ""}`}
                        {...itemPress(item, inCart)}
                      >
                        <PosThumb className="menu-tile__img" src={item.image_url} fallback={null} />
                        <span className="menu-tile__name">{item.name}</span>
                        {unavailable ? (
                          <span className="menu-tile__meta menu-tile__unavailable">Not available</span>
                        ) : (
                          <span className="menu-tile__meta">
                            {compactPriceText(priceHint(item))}
                            {options ? <span className="menu-tile__tag">Options</span> : null}
                          </span>
                        )}
                        {inCart ? (
                          <span className="quick-tile__badge" aria-hidden="true">
                            {inCart}
                          </span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              )
            )}
            <p className="muted quick-menu__hint">Tap adds one · hold (or right-click) for size, options or a note.</p>
          </section>

          <section
            className={`panel quick-cart${editing ? " is-editing" : ""}`}
            id="quick-cart"
            aria-labelledby="quick-cart-title"
          >
            <div className="quick-cart__body">
              {lastSale && !printedBill && !editing ? (
                <LastSaleStrip
                  sale={lastSale}
                  slip={lastSale.snapshot ? slipStamp(lastSale.snapshot, billSlip.slip).tone : undefined}
                  money={money}
                  onPrint={(id) => void sendToPrinter(id, "bill")}
                  onDismiss={() => setLastSale(null)}
                />
              ) : null}

              {printedBill && lastSale?.snapshot ? (
                <div className="qr-wait" role="status">
                  <span className="qr-wait__dot" aria-hidden="true" />
                  <h2 id="quick-cart-title">
                    {tokenText(lastSale.order) ?? "Bill"} · waiting for payment
                    <small>
                      {clockText(lastSale.snapshot.printedAt)}
                      {slipStamp(lastSale.snapshot, billSlip.slip).tone === "failed" ? " · not printed — tap Reprint" : ""}
                    </small>
                  </h2>
                  <button
                    type="button"
                    className="btn btn-ghost qr-wait__btn"
                    disabled={busy}
                    onClick={() => void startEditing(printedBill)}
                    title="Add items, or take some off"
                  >
                    Edit items
                  </button>
                </div>
              ) : editing ? (
                <div className="qr-wait qr-wait--editing" role="status">
                  <span className="qr-wait__dot" aria-hidden="true" />
                  <h2 id="quick-cart-title">
                    Editing {editing.token}
                    <small>Menu adds · − or the bin takes off</small>
                  </h2>
                  <button
                    type="button"
                    className="btn btn-ghost qr-wait__btn"
                    disabled={busy}
                    onClick={cancelEditing}
                    aria-keyshortcuts="Escape"
                  >
                    Cancel <span className="kbd-hint" aria-hidden="true">Esc</span>
                  </button>
                </div>
              ) : (
                <div className="quick-cart__head">
                  <h2 id="quick-cart-title">{empty ? "New bill" : `Bill · ${count} item${count === 1 ? "" : "s"}`}</h2>
                  <div className="qr-order-type" role="group" aria-label="Order type">
                    <button
                      type="button"
                      className={!parcel ? "is-active" : undefined}
                      aria-pressed={!parcel}
                      disabled={busy}
                      onClick={() => changeParcel(false)}
                    >
                      Eat here
                    </button>
                    <button
                      type="button"
                      className={parcel ? "is-active" : undefined}
                      aria-pressed={parcel}
                      aria-keyshortcuts="F2"
                      disabled={busy}
                      onClick={() => changeParcel(true)}
                      title={
                        settings?.packing_charge_enabled ? "Takeaway (F2) · adds each item's packing charge" : "Takeaway (F2)"
                      }
                    >
                      Takeaway
                    </button>
                  </div>
                  {!empty ? (
                    <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setClearAsk(true)}>
                      Clear
                    </button>
                  ) : null}
                </div>
              )}

              {printedBill && lastSale?.snapshot ? (
                <QuickReceipt
                  shopName={shopName}
                  meta={[
                    tokenText(lastSale.order) ?? "Bill",
                    lastSale.snapshot.parcel || lastSale.order?.table_label === QUICK_TAKEAWAY_LABEL ? "Takeaway" : "Eat here",
                    clockText(lastSale.snapshot.printedAt),
                  ]}
                  lines={lastSale.snapshot.lines}
                  totals={lastSale.snapshot.totals}
                  totalText={money(lastSale.total, lastSale.currency)}
                  taxLabel={taxLabel}
                  showTax={!lastSale.snapshot.serverTotal}
                  discountLabel={lastSale.snapshot.discountLabel}
                  money={money}
                  printed
                  {...slipStampProps(slipStamp(lastSale.snapshot, billSlip.slip))}
                />
              ) : editing && editEstimate ? (
                <QuickReceipt
                  shopName={shopName}
                  meta={[editing.token, editing.takeaway ? "Takeaway" : "Eat here", mounted ? clockText(now) : ""]}
                  fixedLines={editing.lines}
                  fixedEdit={{
                    kept: editKept,
                    onStep: (key, dir) => setEditRow(key, (line, kept) => stepKeep(kept, line.qty, dir)),
                    onAll: (key) => setEditRow(key, (line, kept) => (kept === 0 ? line.qty : 0)),
                  }}
                  lines={cart}
                  totals={editEstimate.totals}
                  totalText={money(editEstimate.totals.total, editing.currency)}
                  taxLabel={editing.pricesIncludeTax ? "GST (included)" : "GST"}
                  showTax={editEstimate.exact}
                  money={money}
                  busy={busy}
                  onQty={(key, qty) => changeCart(setCartQty(cart, key, qty))}
                />
              ) : (
                <QuickReceipt
                  shopName={shopName}
                  meta={["New bill", parcel ? "Takeaway" : "Eat here", mounted ? clockText(now) : ""]}
                  lines={cart}
                  totals={localTotals}
                  totalText={totalText}
                  taxLabel={taxLabel}
                  showTax={!serverTotal}
                  discountLabel={discountLabel}
                  money={money}
                  busy={busy}
                  onQty={(key, qty) => changeCart(setCartQty(cart, key, qty))}
                  emptyText="Tap items to start a bill."
                />
              )}
            </div>

            <div className="quick-cart__foot">
              {showGiven && payTotal ? (
                <CashGiven total={payTotal} value={given} disabled={busy} money={money} onChange={setGiven} />
              ) : null}

              {printNote ? (
                <p className="qr-print-note" role="status">
                  {printNote}
                </p>
              ) : null}
              {editing && editEmpty ? (
                <p className="qr-edit__note" role="status">
                  That is every item. To cancel the whole bill,{" "}
                  <Link href={`/pos/ticket/${editing.orderId}`}>open the ticket</Link> and cancel the order.
                </p>
              ) : null}
              {editing && editRemove.length > 0 && !editEmpty ? (
                <div
                  className="qr-edit"
                  role="group"
                  aria-label={`Taking off ${removedCount(editing.lines, editKeep)} item(s), ${money(removedValue(editing.lines, editKeep), editing.currency)}`}
                >
                  <div className="disc-reason-chips" role="group" aria-label="Reason">
                    {VOID_REASONS.map((r) => (
                      <button
                        key={r}
                        type="button"
                        className="disc-reason-chip"
                        aria-pressed={editReason === r}
                        disabled={busy}
                        onClick={() => {
                          setEditReason(r);
                          newAttempt();
                          setError(null);
                        }}
                      >
                        {r}
                      </button>
                    ))}
                  </div>
                  <div className="qr-edit__fields">
                    <label className="sr-only" htmlFor="qr-edit-reason">
                      Reason (at least 3 characters)
                    </label>
                    <input
                      id="qr-edit-reason"
                      ref={editReasonRef}
                      className="qr-edit__input"
                      placeholder="Reason: tap one or type"
                      value={editReason}
                      maxLength={255}
                      disabled={busy}
                      onChange={(e) => {
                        setEditReason(e.target.value);
                        newAttempt();
                        setError(null);
                      }}
                    />
                    {editNeedsPin ? (
                      <label className="qr-edit__pin">
                        <span className="sr-only">Manager PIN (4–6 digits)</span>
                        <input
                          ref={editPinRef}
                          className="qr-edit__input"
                          type="password"
                          inputMode="numeric"
                          autoComplete="off"
                          pattern="[0-9]*"
                          maxLength={6}
                          placeholder="Manager PIN"
                          value={editPin}
                          disabled={busy}
                          onChange={(e) => {
                            setEditPin(e.target.value.replace(/\D/g, "").slice(0, 6));
                            setError(null);
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              void saveEdit(true);
                            }
                          }}
                        />
                      </label>
                    ) : null}
                  </div>
                </div>
              ) : null}
              {editing && error ? (
                <div className="error qr-edit__error" role="alert">
                  {error}
                </div>
              ) : null}
              <div className="qr-tiles">
                {editing ? (
                  <button
                    type="button"
                    className="qr-tile qr-tile--print"
                    disabled={busy || !editChanged || editEmpty}
                    onClick={() => void saveEdit(true)}
                    aria-keyshortcuts="F4"
                    title="Save the changes and print the bill again"
                  >
                    <TileIcon name="print" />
                    <span className="qr-tile__label">Print bill</span>
                    <small>updated · F4</small>
                  </button>
                ) : printedBill ? (
                  <button
                    type="button"
                    className="qr-tile qr-tile--reprint"
                    disabled={busy}
                    onClick={() => void sendToPrinter(printedBill.id, "pre-bill")}
                  >
                    <TileIcon name="print" />
                    <span className="qr-tile__label">Reprint</span>
                    <small>pre-bill</small>
                  </button>
                ) : (
                  <button
                    type="button"
                    className="qr-tile qr-tile--print"
                    disabled={busy || empty}
                    onClick={() => void sell("bill")}
                    aria-keyshortcuts="F4"
                    title="Print the bill now; take the payment later"
                  >
                    <TileIcon name="print" />
                    <span className="qr-tile__label">Print bill</span>
                    <small>pay later · F4</small>
                  </button>
                )}
                <button
                  type="button"
                  className="qr-tile qr-tile--cash qr-tile--pay"
                  disabled={busy || !canPay}
                  onClick={() => void pay("cash")}
                  aria-keyshortcuts="F8"
                >
                  <TileIcon name="cash" />
                  <span className="qr-tile__label">{busy ? "Saving…" : "Cash"}</span>
                  <small>{payTotalText ? `${payTotalText} · F8` : "F8"}</small>
                </button>
                <button
                  type="button"
                  className="qr-tile qr-tile--upi qr-tile--pay"
                  disabled={busy || !canPay}
                  onClick={() => void pay("upi")}
                  aria-keyshortcuts="F9"
                >
                  <TileIcon name="upi" />
                  <span className="qr-tile__label">UPI</span>
                  <small>{payTotalText ? `${payTotalText} · F9` : "F9"}</small>
                </button>
              </div>
              <div className="quick-actions quick-actions--qb">
                <button type="button" className="btn btn-ghost" disabled={busy || !canPay} onClick={() => void pay("card")}>
                  Card
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy || !canPay}
                  onClick={() => openSplit()}
                  aria-keyshortcuts="F7"
                  title="Part cash, the rest on UPI or card (F7)"
                >
                  Split pay
                </button>
                <button
                  type="button"
                  className={`btn btn-ghost${showGiven ? " is-active" : ""}`}
                  aria-expanded={showGiven}
                  disabled={!canPay}
                  onClick={() => setShowGiven((v) => !v)}
                >
                  Cash given…
                </button>
                {editing ? (
                  <>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy || !editChanged || editEmpty}
                      onClick={() => void saveEdit(false)}
                      title="Save the changes without printing"
                    >
                      Save only
                    </button>
                    <MoreMenu
                      disabled={busy}
                      items={[
                        {
                          label: "Fix on ticket",
                          hint: "Move or change an option; nothing here is saved",
                          onSelect: () => router.push(`/pos/ticket/${editing.orderId}`),
                        },
                      ]}
                    />
                  </>
                ) : printedBill ? (
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy}
                    onClick={() => setLastSale(null)}
                    aria-keyshortcuts="Escape"
                    title="The bill stays in Unpaid bills"
                  >
                    New bill <span className="kbd-hint" aria-hidden="true">Esc</span>
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      className={`btn btn-ghost qr-discount-btn${discount ? " has-discount" : ""}`}
                      disabled={busy || empty}
                      onClick={openDiscount}
                      aria-keyshortcuts="F6"
                      title={discount ? `${discountLabel} — tap to change or remove (F6)` : "Discount on this bill (F6)"}
                      aria-label={discount ? `${discountLabel}, change or remove` : undefined}
                    >
                      {discount ? `${quickDiscountShort(discount, money)} off` : "Discount"}
                    </button>
                    <MoreMenu
                      disabled={busy}
                      items={[
                        {
                          label: "Open as ticket",
                          hint: "For anything else; the order stays open",
                          disabled: empty,
                          onSelect: openAsTicket,
                        },
                      ]}
                    />
                  </>
                )}
              </div>
            </div>
          </section>
        </div>
      </main>

      <div className="pos-dock" role="group" aria-label="Quick bill actions">
        <a className="btn btn-ghost pos-dock__summary" href="#quick-cart">
          <span>
            {editing ? "Editing" : printedBill ? "Printed bill" : `${count} item${count === 1 ? "" : "s"}`}
          </span>
          <small>{payTotalText || totalText}</small>
        </a>
        <button type="button" className="btn btn-primary" disabled={busy || !canPay} onClick={() => void pay("cash")}>
          Cash
        </button>
        <button type="button" className="btn btn-secondary" disabled={busy || !canPay} onClick={() => void pay("upi")}>
          UPI
        </button>
      </div>

      {pickItem ? (
        <AddItemSheet
          item={pickItem}
          qtys={pickQtys}
          busy={false}
          money={money}
          error={error}
          kitchenNotes={kitchenNotes}
          onSetQty={(key, qty) => setPickQtys((prev) => ({ ...prev, [key]: Math.max(0, Math.min(99, Math.floor(qty))) }))}
          onConfirm={confirmSheet}
          onCancel={() => {
            setPickItem(null);
            setPickQtys({});
          }}
        />
      ) : null}

      {discountOpen ? (
        <QuickDiscountSheet
          current={discount}
          subtotal={localTotals.subtotal}
          currency={currency}
          money={money}
          preview={(draft) => {
            const t = estimateQuickTotal(cart, taxCtx, { parcel, discount: draft });
            return { discount: t.discount, total: t.total };
          }}
          selfApproves={selfApproves}
          busy={discountBusy}
          error={discountError}
          onApply={(d) => void applyDiscount(d)}
          onRemove={removeDiscount}
          onClose={() => {
            if (discountBusy) return;
            setDiscountOpen(false);
            setDiscountError(null);
          }}
        />
      ) : null}

      {splitFor ? (
        <SplitPaySheet
          title={typeof splitFor === "object" ? `Split pay · ${unpaidBillTitle(splitFor)}` : "Split pay"}
          total={(typeof splitFor === "object" ? splitFor.amount_due : payTotal) ?? "0"}
          money={(v) =>
            money(v, typeof splitFor === "object" ? splitFor.currency_code : editing?.currency ?? printedBill?.currency_code)
          }
          busy={busy}
          onPay={paySplit}
          onCancel={() => setSplitFor(null)}
        />
      ) : null}

      {ticketAsk ? (
        <ConfirmSheet
          title="Open as ticket without the discount?"
          confirmLabel="Open as ticket"
          cancelLabel="Keep here"
          onConfirm={() => {
            setTicketAsk(false);
            void sell("hold");
          }}
          onCancel={() => setTicketAsk(false)}
        >
          The discount{discount ? ` (${quickDiscountShort(discount, money)})` : ""} isn&apos;t carried over — add it again on the ticket.
        </ConfirmSheet>
      ) : null}

      {settling && !(splitFor && typeof splitFor === "object") ? (
        <SettleSheet
          bill={settling}
          busy={busy}
          error={settleError}
          money={money}
          onSettle={(m) => void settle(m)}
          onSplit={() => openSplit(settling)}
          onEditItems={settling.order_id && cart.length === 0 && !editing ? () => void startEditing(settling) : undefined}
          onCancel={() => {
            if (busy) return;
            setSettling(null);
            setSettleError(null);
          }}
        />
      ) : null}

      {clearAsk ? (
        <ConfirmSheet
          title="Clear this bill?"
          confirmLabel="Clear"
          cancelLabel="Keep"
          danger
          onConfirm={() => {
            setClearAsk(false);
            changeCart([]);
            setGiven("");
          }}
          onCancel={() => setClearAsk(false)}
        >
          Nothing was saved yet — the {count} item{count === 1 ? "" : "s"} are just removed.
        </ConfirmSheet>
      ) : null}

      {helpOpen ? <ShortcutHelp rows={QUICK_SHORTCUT_HELP} onClose={() => setHelpOpen(false)} /> : null}
    </div>
  );
}

/** Result of the last sale: number · token · total · method · change, with Print / Show bill. */
function LastSaleStrip({
  sale,
  slip,
  money,
  onPrint,
  onDismiss,
}: {
  sale: LastSale;
  /** Print bill: what its slip did (quick-bill.md § Pre-bill slip). */
  slip?: SlipStamp["tone"];
  money: (v: string | number | null | undefined, cur?: string) => string;
  /** Bill not printed when paid (shop setting): send it to the bill printer. */
  onPrint: (invoiceId: string) => void;
  onDismiss: () => void;
}) {
  const token = tokenText(sale.order);
  const amount = money(sale.total, sale.currency);
  let headline: string;
  if (sale.offline) {
    headline =
      sale.action === "bill"
        ? `Saved offline · ${amount} — the bill prints when back online`
        : `Saved offline · ${amount} ${sale.split ?? (sale.method ? METHOD_LABEL[sale.method] : "")} — bill number and print after sync`;
  } else if (sale.action === "bill") {
    const what = slip === "sending" ? "Bill printing…" : slip === "failed" ? "Bill not printed" : "Bill printed";
    headline = `${what} · ${amount} — waiting for payment`;
  } else {
    const who = sale.settledTitle ? `${sale.settledTitle} paid` : "Paid";
    headline = `${who} · ${amount} ${sale.split ?? (sale.method ? METHOD_LABEL[sale.method] : "")}`;
  }
  const note = sale.printSkipped ? "No slip printed — tap Print if the guest wants the bill." : null;
  return (
    <div className={`quick-last${sale.offline ? " is-offline" : ""}`} role="status">
      <div className="quick-last__text">
        <strong>{headline}</strong>
        <span>
          {[sale.invoice && !sale.offline && sale.action === "pay" ? sale.invoice.number : null, token]
            .filter(Boolean)
            .join(" · ")}
        </span>
        {note ? <span>{note}</span> : null}
        {sale.change ? (
          <span className="quick-last__change">
            Return <strong>{money(sale.change, sale.currency)}</strong>
          </span>
        ) : null}
      </div>
      <div className="quick-last__actions">
        {sale.invoice && !sale.offline ? (
          sale.printSkipped ? (
            <button type="button" className="btn btn-ghost" onClick={() => onPrint(sale.invoice!.id)}>
              Print
            </button>
          ) : (
            <Link className="btn btn-ghost" href={`/pos/receipt/${sale.invoice.id}`}>
              {sale.action === "bill" ? "Show bill" : "Print"}
            </Link>
          )
        ) : null}
        <button type="button" className="btn btn-ghost" onClick={onDismiss} aria-label="Hide last bill">
          ✕
        </button>
      </div>
    </div>
  );
}

type SlipStamp = { stamp: string; stampSub: string; tone: SlipStampTone };

/**
 * The printed bill's stamp (quick-bill.md § Pre-bill slip), the ticket's words: PRINTED only
 * when the print app answered printed; PRINTING… while it has the slip; amber NOT PRINTED with
 * the reason when it failed or nothing was queued (no bill printer). Reprint sends it again.
 */
function slipStamp(snapshot: PrintedSnapshot, slip: PreBillSlip | null): SlipStamp {
  const of = (s: ReturnType<typeof preBillStamp>): SlipStamp => ({ stamp: s.title, stampSub: s.sub, tone: s.tone });
  if (snapshot.printed === false) return { stamp: "Updated", stampSub: "Not paid", tone: "printed" };
  if (slip && slip.state !== "sending") return of(preBillStamp(slip));
  if (snapshot.jobId === null) return { stamp: "Not printed", stampSub: "Tap Reprint", tone: "failed" };
  if (slip?.state === "sending" || snapshot.jobId) return of(preBillStamp({ state: "sending", error: "" }));
  return of(preBillStamp({ state: "printed", error: "" }));
}

function slipStampProps(s: SlipStamp) {
  return { stamp: s.stamp, stampSub: s.stampSub, stampTone: s.tone };
}

/** "12:41 pm" in the device's locale (receipt preview meta row). */
function clockText(ms: number): string {
  return new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}


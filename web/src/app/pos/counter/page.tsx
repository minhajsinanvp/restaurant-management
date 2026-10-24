"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useMemo, useRef, useState, type MouseEvent, type PointerEvent } from "react";

import { FullscreenButton } from "@/components/FullscreenButton";
import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import type { ModuleKey } from "@/lib/admin/planModules";
import { AddItemSheet, SINGLE_QTY_KEY } from "@/components/pos/AddItemSheet";
import { CashGiven } from "@/components/pos/CashGiven";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { OpenTicketsMenu } from "@/components/pos/OpenTickets";
import { PosThumb } from "@/components/pos/PosThumb";
import { PrinterStatusPill } from "@/components/pos/PrinterStatusPill";
import { QuickDiscountSheet } from "@/components/pos/QuickDiscountSheet";
import { QuickReceipt } from "@/components/pos/QuickReceipt";
import { RemoveItemsSheet, type RemoveItemsResult } from "@/components/pos/RemoveItemsSheet";
import { ShortcutHelp } from "@/components/pos/ShortcutHelp";
import { SplitPaySheet } from "@/components/pos/SplitPaySheet";
import { StaffMenu } from "@/components/pos/StaffMenu";
import { SettleSheet, UnpaidBillsMenu, unpaidBillTitle } from "@/components/pos/UnpaidBills";
import { applyAvailability, isUnavailable, unavailableItemId } from "@/lib/menuAvailability";
import { lineModifierNames } from "@/lib/lineModifiers";
import { APPROVAL_HEADER, isApprovalCancelled, promptManagerApproval, withManagerApproval } from "@/lib/managerApproval";
import { formatCurrency, moneyUnits, unitsToMoney } from "@/lib/money";
import { APP_MODULE, hasPlanFeature } from "@/lib/planGates";
import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { LINE_DISCOUNT_OFFLINE_MESSAGE } from "@/lib/pos/lineDiscounts";
import { loadCache, saveCache } from "@/lib/pos/offline/cache";
import { openTicketsWithoutBill } from "@/lib/pos/openTickets";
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
  roleCanBill,
  savePosHome,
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
import {
  listUnpaidBills,
  postQuickAdd,
  postQuickSale,
  printOnBillPrinter,
  settleBill,
  type UnpaidBill,
} from "@/lib/pos/quickSale";
import { clearSession } from "@/lib/pos/session";
import type { CatalogCategory, Invoice, KitchenNote, MenuItem, Order } from "@/lib/pos/types";
import { usePosSession } from "@/lib/pos/usePosSession";
import { staffLabel } from "@/lib/staffLabel";
import { QUICK_KEYS, QUICK_SHORTCUT_HELP, useShortcuts } from "@/lib/ui/shortcuts";
import { isOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

/** The "Top sellers" chip's value (a real category could be called "top"). */
const TOP_SELLERS = "__top_sellers";
/** Quick bill opens on Top sellers when it has at least this many items (quick-bill.md). */
const TOP_SELLERS_MIN = 4;
/** Last top-sellers list, so the chip still works offline. */
const TOP_CACHE_KEY = "meelmate.pos.top_sellers";

function readTopCache(): string[] {
  try {
    const raw = window.localStorage.getItem(TOP_CACHE_KEY);
    const ids = raw ? (JSON.parse(raw) as unknown) : null;
    return Array.isArray(ids) ? ids.filter((v): v is string => typeof v === "string") : [];
  } catch {
    return [];
  }
}

function writeTopCache(ids: string[]) {
  try {
    window.localStorage.setItem(TOP_CACHE_KEY, JSON.stringify(ids));
  } catch {
    /* per-device convenience only */
  }
}

/** Unpaid bills refresh while visible (same pace as the floor). */
const UNPAID_POLL_MS = 8000;
/** A press this long on a tile opens the add-item sheet (qty, size, options, note). */
const LONG_PRESS_MS = 500;
/** Shop switches the total depends on, kept per device so the total still works offline. */
const SETTINGS_CACHE_KEY = "meelmate.pos.quick_settings";

type ShopSettings = QuickTaxContext & {
  waiters_can_bill?: boolean;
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
  /** "Discount 10% · Regular customer" when the bill carries a discount. */
  discountLabel?: string;
};

/** Add items mode (quick-bill.md § Add items to a printed bill): the open bill new items go on. */
type AddTarget = {
  invoiceId: string;
  orderId: string;
  /** "Token 3" (or the order label) for the slip and the band. */
  token: string;
  title: string;
  takeaway: boolean;
  /** Rows already on the bill, read-only on the slip. */
  lines: QuickCartLine[];
  total: string;
  currency: string;
  /** The bill charges packing (`packing_applied`) / prices include GST: the estimate follows it. */
  packing: boolean;
  pricesIncludeTax: boolean;
};

/** `GET /billing/invoices/<id>/` row fields the add mode reads. */
type BillLineRow = {
  id: string;
  menu_item: string | null;
  variant: string | null;
  name_snapshot: string;
  quantity: string;
  unit_price: string;
  tax_rate?: string;
  packing_unit_charge?: string;
  modifiers?: unknown;
};

function billLineToCart(line: BillLineRow): QuickCartLine {
  return {
    key: `bill:${line.id}`,
    menu_item_id: line.menu_item ?? "",
    variant_id: line.variant,
    name: line.name_snapshot,
    modifier_names: lineModifierNames(line.modifiers as Parameters<typeof lineModifierNames>[0]),
    modifier_option_ids: [],
    kitchen_note: "",
    unit_price: line.unit_price,
    qty: Number(line.quantity) || 0,
    tax_rate: line.tax_rate ?? "0",
    packing_unit: line.packing_unit_charge ?? "0.00",
  };
}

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
type SplitTarget = "cart" | "printed" | "adding" | UnpaidBill;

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

function tokenText(order: Pick<Order, "token_number" | "token_label"> | null | undefined): string | null {
  if (!order) return null;
  if (order.token_label) return order.token_label;
  return order.token_number ? `Token ${order.token_number}` : null;
}

export default function QuickBillPage() {
  const router = useRouter();
  const session = usePosSession();

  const [menu, setMenu] = useState<MenuItem[]>([]);
  const [categories, setCategories] = useState<CatalogCategory[]>([]);
  const [kitchenNotes, setKitchenNotes] = useState<KitchenNote[] | null>(null);
  const [settings, setSettings] = useState<ShopSettings | null>(null);
  const [features, setFeatures] = useState<string[] | null>(null);
  const [moduleDenied, setModuleDenied] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const [category, setCategory] = useState("all");
  /** The cashier picked a chip: the first top-sellers load no longer switches to it. */
  const categoryPicked = useRef(false);
  /** Most-sold item ids of the last 30 days, best first (GET /catalog/items/top/). */
  const [topIds, setTopIds] = useState<string[]>([]);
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
  const [adding, setAdding] = useState<AddTarget | null>(null);
  /** − Remove items (quick-bill.md § Remove items): the bill, and where Cancel goes back to. */
  const [removing, setRemoving] = useState<{ bill: UnpaidBill; back: "panel" | "settle" } | null>(null);
  /** "Bill sent to the printer." after Print / Reprint on request; clears itself. */
  const [printNote, setPrintNote] = useState<string | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);

  const [pickItem, setPickItem] = useState<MenuItem | null>(null);
  const [pickQtys, setPickQtys] = useState<Record<string, number>>({});

  const [unpaid, setUnpaid] = useState<UnpaidBill[]>([]);
  const [unpaidOff, setUnpaidOff] = useState(false);
  /** Shop without tables: open orders with no bill yet (quick-bill.md § Open tickets and the name menu). */
  const [openTickets, setOpenTickets] = useState<Order[]>([]);
  const [settling, setSettling] = useState<UnpaidBill | null>(null);
  const [settleError, setSettleError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());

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
  const has = (key: ModuleKey) => features == null || hasPlanFeature(features, key);

  // ---- load -------------------------------------------------------------------------

  const load = useCallback(async () => {
    try {
      const [items, cats, prefs, me, notes] = await Promise.all([
        api<MenuItem[]>("/catalog/items/"),
        api<CatalogCategory[]>("/catalog/categories/").catch(() => [] as CatalogCategory[]),
        api<ShopSettings>("/tenant/settings/").catch(() => null),
        api<{ features?: string[] }>("/tenant/me/").catch(() => null),
        api<KitchenNote[]>("/catalog/kitchen-notes/").catch(() => null),
      ]);
      // Top sellers (quick-bill.md § Short codes and top sellers): optional, cached for offline.
      void api<{ menu_item_id: string; quantity: string }[]>("/catalog/items/top/")
        .then((rows) => {
          const ids = rows.map((r) => r.menu_item_id);
          setTopIds(ids);
          writeTopCache(ids);
        })
        .catch(() => setTopIds(readTopCache()));
      setMenu(items.filter(Boolean));
      setCategories([...cats].sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0)));
      if (prefs) {
        const s: ShopSettings = {
          currency_code: prefs.currency_code || items[0]?.currency_code || "INR",
          tax_regime: prefs.tax_regime,
          prices_include_tax: !!prefs.prices_include_tax,
          packing_charge_enabled: !!prefs.packing_charge_enabled,
          waiters_can_bill: prefs.waiters_can_bill !== false,
          name: prefs.name || undefined,
        };
        setSettings(s);
        writeSettingsCache(s);
      } else {
        setSettings((prev) => prev ?? readSettingsCache());
      }
      if (me) {
        setFeatures(me.features ?? null);
        if (me.features && !hasPlanFeature(me.features, APP_MODULE.pos)) {
          clearSession();
          setModuleDenied(true);
        }
      }
      const presets = Array.isArray(notes) ? notes : undefined;
      const cached = await loadCache();
      await saveCache(items, cached?.floor || [], presets);
      setKitchenNotes(presets ?? cached?.kitchen_notes ?? null);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      const cached = await loadCache();
      setSettings((prev) => prev ?? readSettingsCache());
      if (cached?.menu_items?.length) {
        setMenu(cached.menu_items);
        setKitchenNotes(cached.kitchen_notes ?? null);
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
    // Floor's New takeaway opens /pos/counter?takeaway=1 (quick-bill.md "Cart").
    if (new URLSearchParams(window.location.search).get("takeaway") === "1") {
      setParcel(true);
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  // A role that can't bill has nothing to do here (quick-bill.md § Opening).
  useEffect(() => {
    if (!session.ready || !settings || !role) return;
    if (!roleCanBill(role, settings.waiters_can_bill !== false)) router.replace("/pos/floor");
  }, [role, router, session.ready, settings]);

  const refreshUnpaid = useCallback(async () => {
    if (unpaidOff) return;
    try {
      // Newest first: the customer at the counter most likely got their bill a moment ago.
      const rows = await listUnpaidBills();
      setUnpaid([...rows].sort((a, b) => b.created_at.localeCompare(a.created_at)));
      setNow(Date.now());
    } catch (err) {
      // Older API (404) or no billing rights: hide the strip instead of nagging.
      if (err instanceof ApiError && (err.status === 404 || err.status === 403)) setUnpaidOff(true);
    }
  }, [unpaidOff]);

  usePolling(refreshUnpaid, {
    intervalMs: UNPAID_POLL_MS,
    enabled: session.ready && !!session.token && canBill && !unpaidOff,
  });

  /** Known to have no Tables module (unknown → the Floor link, as before). */
  const noTables = features != null && !hasPlanFeature(features, "tables.floor");

  const refreshOpenTickets = useCallback(async () => {
    try {
      setOpenTickets(openTicketsWithoutBill(await api<Order[]>("/orders/?active=1")));
      setNow(Date.now());
    } catch {
      /* offline: keep the last list */
    }
  }, []);

  usePolling(refreshOpenTickets, {
    intervalMs: UNPAID_POLL_MS,
    enabled: session.ready && !!session.token && canBill && noTables,
  });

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

  const localTotals = useMemo(
    () => estimateQuickTotal(cart, settings ?? { currency_code: currency }, { parcel, discount }),
    [cart, settings, currency, parcel, discount],
  );
  const selfApproves = role === "owner" || role === "manager";
  const discountLabel = discount ? `Discount ${quickDiscountShort(discount, money)} · ${discount.reason}` : undefined;
  const total = serverTotal ?? localTotals.total;
  const count = cartCount(cart);

  /**
   * Add mode: the bill's total + what the new items add (estimated with the bill's own
   * packing / GST-inclusive switches). `addExact`: the device's figure matched the bill before,
   * so its GST line can be shown.
   */
  const addEstimate = useMemo(() => {
    if (!adding) return null;
    const ctx: QuickTaxContext = {
      ...(settings ?? { currency_code: adding.currency }),
      currency_code: adding.currency,
      prices_include_tax: adding.pricesIncludeTax,
      packing_charge_enabled: adding.packing,
    };
    const before = estimateQuickTotal(adding.lines, ctx, { parcel: adding.packing });
    const after = estimateQuickTotal([...adding.lines, ...cart], ctx, { parcel: adding.packing });
    const exact = moneyUnits(before.total) === moneyUnits(adding.total);
    const totalUnits = moneyUnits(adding.total) + moneyUnits(after.total) - moneyUnits(before.total);
    return { totals: { ...after, total: unitsToMoney(totalUnits) }, exact };
  }, [adding, cart, settings]);
  const addTotals = addEstimate?.totals ?? null;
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
        snapshot: action === "bill" && data?.invoice ? snapshot : undefined,
        // "Print only when asked" (quick-bill.md § Printing when a bill is paid).
        printSkipped: "queued" in res && res.queued ? false : res.meta?.bill_print_skipped === true,
        split: split ? splitLabel(split, data?.invoice?.total ?? shownTotal, money) : undefined,
      });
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
    if (busy || adding || printedBill || cart.length === 0) return;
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
      setUnpaid((prev) => prev.filter((b) => b.id !== bill.id));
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
    !adding && cart.length === 0 && lastSale?.action === "bill" && lastSale.invoice && lastSale.snapshot && !lastSale.offline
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
  const payTotal = adding
    ? cart.length === 0
      ? null
      : addTotals?.total ?? null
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
      await printOnBillPrinter(invoiceId);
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
    if (adding) return addAndPay(method, split);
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
    setSplitFor(adding ? "adding" : printedBill ? "printed" : "cart");
  }

  /** Split pay sheet → Pay: the sheet closes; errors show where that payment's errors always do. */
  function paySplit(split: QuickSplit) {
    const target = splitFor;
    setSplitFor(null);
    if (target && typeof target === "object") void settle("cash", undefined, split);
    else void pay("cash", split);
  }

  /** Open a printed bill for more items: its rows come from the server (it may be an old bill). */
  async function startAdding(bill: UnpaidBill) {
    if (busy) return;
    if (!bill.order_id) {
      setError("This bill has no order — add items on the ticket.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const inv = await api<Invoice & { lines?: BillLineRow[] }>(`/billing/invoices/${bill.id}/`);
      if (inv.status !== "open") {
        setError("This bill was already paid or cancelled — start a new bill.");
        void refreshUnpaid();
        return;
      }
      setAdding({
        invoiceId: inv.id,
        orderId: bill.order_id,
        token: bill.token_number ? `Token ${bill.token_number}` : bill.label || bill.order_number || "Bill",
        title: unpaidBillTitle(bill),
        takeaway: bill.label === QUICK_TAKEAWAY_LABEL || !!inv.packing_applied,
        lines: (inv.lines ?? []).map(billLineToCart),
        total: inv.total,
        currency: inv.currency_code || bill.currency_code || currency,
        packing: !!inv.packing_applied,
        pricesIncludeTax: !!inv.prices_include_tax,
      });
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

  function cancelAdding() {
    setAdding(null);
    changeCart([]);
    setGiven("");
    setShowGiven(false);
  }

  /** Items came off a bill (`quick-remove`): the panel shows the updated bill, ready to pay. */
  function itemsRemoved(res: RemoveItemsResult) {
    setRemoving(null);
    setLastSale({
      action: "bill",
      method: null,
      total: res.invoice.total,
      currency: res.invoice.currency_code || currency,
      change: null,
      invoice: res.invoice,
      order: res.order,
      offline: false,
      snapshot: {
        lines: res.lines,
        totals: res.totals,
        parcel: res.parcel,
        // Discounts on the bill: the device's GST split is only an estimate, so hide it.
        serverTotal: !res.exact,
        printedAt: Date.now(),
        printed: res.printed,
        discountLabel: res.discount
          ? `Discount ${quickDiscountShort(res.discount, money)} · ${res.discount.reason}`
          : undefined,
      },
    });
    setError(null);
    setGiven("");
    setShowGiven(false);
    void refreshUnpaid();
    searchRef.current?.focus();
  }

  /** Put the new items on the bill (`quick-add`); the panel then shows the updated bill. */
  async function addItems(printPreBill: boolean): Promise<{ order: Order; invoice: Invoice } | null> {
    const target = adding;
    if (!target || !addTotals || busy || cart.length === 0) return null;
    const key = saleKey.current ?? newClientUuid();
    saleKey.current = key;
    setBusy(true);
    setError(null);
    try {
      const res = await postQuickAdd({
        orderId: target.orderId,
        lines: buildQuickSaleBody(cart, { clientUuid: key, action: "bill" }).lines,
        printPreBill,
        clientUuid: key,
      });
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
          lines: [...target.lines, ...cart],
          totals: addTotals,
          parcel: target.takeaway,
          // Discounts on the bill: the device's GST split is only an estimate, so hide it.
          serverTotal: moneyUnits(addTotals.total) !== moneyUnits(res.invoice.total),
          printedAt: Date.now(),
          printed: printPreBill,
        },
      });
      setAdding(null);
      changeCart([]);
      if (printPreBill) {
        setGiven("");
        setShowGiven(false);
      }
      void refreshUnpaid();
      searchRef.current?.focus();
      return res;
    } catch (err) {
      if (err instanceof ApiError && (err.status === 0 || err.code === "network_error")) {
        setError("You're offline — adding items to a bill needs a connection.");
        return null;
      }
      if (err instanceof ApiError && (err.code === "bill_not_open" || err.code === "split_bill")) {
        setAdding(null);
        void refreshUnpaid();
      }
      markUnavailableFrom(err);
      setError(err instanceof ApiError ? err.message : "Could not add the items — try again");
      return null;
    } finally {
      setBusy(false);
    }
  }

  /** Add the items and take the payment at once: no updated pre-bill, the tax invoice prints. */
  async function addAndPay(method: QuickPayMethod, split?: QuickSplit) {
    const res = await addItems(false);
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
      [QUICK_KEYS.printBill]: () => void (adding ? addItems(true) : sell("bill")),
      [QUICK_KEYS.keepUnpaid]: () => {
        if (adding) cancelAdding();
        else if (printedBill) setLastSale(null);
      },
      [QUICK_KEYS.takeaway]: () => {
        if (!adding && !printedBill && !busy) changeParcel(!parcel);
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

  /** Top sellers still on the menu, best first. */
  const topItems = useMemo(() => {
    const byId = new Map(menu.map((m) => [m.id, m]));
    return topIds.map((id) => byId.get(id)).filter((m): m is MenuItem => Boolean(m));
  }, [menu, topIds]);
  const topRank = useMemo(() => new Map(topItems.map((m, i) => [m.id, i])), [topItems]);
  const showTopChip = topItems.length >= TOP_SELLERS_MIN;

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

  if (moduleDenied) {
    return <PlanModuleUnavailable product="pos" feature={APP_MODULE.pos} />;
  }

  const empty = cart.length === 0;
  const totalText = money(total);
  const payTotalText = payTotal ? money(payTotal, adding?.currency ?? printedBill?.currency_code) : "";
  const shopName = settings?.name || session.slug || "Bill";
  const taxLabel = settings?.prices_include_tax ? "GST (included)" : "GST";
  const showDayBills = ["owner", "manager", "cashier"].includes(role || "");

  return (
    <div className="app-shell app-shell--quick">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>Quick bill</strong>
            <span>{session.ready ? `${session.slug || "—"} · ${staffLabel(session.user)}` : "…"}</span>
          </div>
        </div>
        <div className="topbar-actions">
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
          <PrinterStatusPill />
          {noTables ? (
            <OpenTicketsMenu
              orders={openTickets}
              now={now}
              disabled={busy}
              onPick={(o) => router.push(`/pos/ticket/${o.id}`)}
            />
          ) : (
            <Link className="btn btn-ghost" href="/pos/floor" onClick={() => savePosHome("floor")}>
              Floor
            </Link>
          )}
          {showDayBills && has("billing.bills") ? (
            <Link className="btn btn-ghost" href="/pos/bills">
              Bills
            </Link>
          ) : null}
          {showDayBills && has("billing.day_close") ? (
            <Link className="btn btn-ghost" href="/pos/day">
              Day
            </Link>
          ) : null}
          {session.ready && session.user ? (
            <StaffMenu name={staffLabel(session.user)} role={role} onNote={setPrintNote} onError={setError} />
          ) : null}
          <FullscreenButton />
          <button
            type="button"
            className="btn btn-ghost kbd-only"
            onClick={() => setHelpOpen(true)}
            aria-keyshortcuts="Shift+/ F1"
          >
            Shortcuts <span className="kbd-hint" aria-hidden="true">?</span>
          </button>
        </div>
      </header>

      <main className="main main--quick">
        {error ? (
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
                    } else if (e.key === "Escape" && adding) {
                      e.preventDefault();
                      cancelAdding();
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
                            {quickAddNeedsSheet(item) ? "pick · " : ""}
                            {priceHint(item)}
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

          <section className="panel quick-cart" id="quick-cart" aria-labelledby="quick-cart-title">
            <div className="quick-cart__body">
              {lastSale && !printedBill && !adding ? (
                <LastSaleStrip
                  sale={lastSale}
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
                    <small>{clockText(lastSale.snapshot.printedAt)}</small>
                  </h2>
                  <div className="qr-wait__actions">
                    <button
                      type="button"
                      className="btn btn-ghost qr-wait__btn"
                      disabled={busy}
                      onClick={() => void startAdding(printedBill)}
                    >
                      + Add items
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost qr-wait__btn"
                      disabled={busy}
                      onClick={() => setRemoving({ bill: printedBill, back: "panel" })}
                    >
                      − Remove items
                    </button>
                  </div>
                </div>
              ) : adding ? (
                <div className="qr-wait qr-wait--adding" role="status">
                  <span className="qr-wait__dot" aria-hidden="true" />
                  <h2 id="quick-cart-title">
                    Adding to {adding.title}
                    <small>Tap items, then Print bill or take the payment</small>
                  </h2>
                  <Link className="btn btn-ghost qr-wait__btn" href={`/pos/ticket/${adding.orderId}`}>
                    Fix on ticket
                  </Link>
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
                  stamp={lastSale.snapshot.printed === false ? "Updated" : "Printed"}
                />
              ) : adding && addEstimate ? (
                <QuickReceipt
                  shopName={shopName}
                  meta={[adding.token, adding.takeaway ? "Takeaway" : "Eat here", mounted ? clockText(now) : ""]}
                  fixedLines={adding.lines}
                  lines={cart}
                  totals={addEstimate.totals}
                  totalText={money(addEstimate.totals.total, adding.currency)}
                  taxLabel={adding.pricesIncludeTax ? "GST (included)" : "GST"}
                  showTax={addEstimate.exact}
                  money={money}
                  busy={busy}
                  onQty={(key, qty) => changeCart(setCartQty(cart, key, qty))}
                  emptyText="Tap menu items to add them to this bill."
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
              <div className="qr-tiles">
                {adding ? (
                  <button
                    type="button"
                    className="qr-tile qr-tile--print"
                    disabled={busy || empty}
                    onClick={() => void addItems(true)}
                    aria-keyshortcuts="F4"
                    title="Add the items to this bill and print it again"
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
                {adding ? (
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy}
                    onClick={cancelAdding}
                    aria-keyshortcuts="Escape"
                  >
                    Cancel <span className="kbd-hint" aria-hidden="true">Esc</span>
                  </button>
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
            {adding ? `Adding ${count}` : printedBill ? "Printed bill" : `${count} item${count === 1 ? "" : "s"}`}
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
            const t = estimateQuickTotal(cart, settings ?? { currency_code: currency }, { parcel, discount: draft });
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
            money(v, typeof splitFor === "object" ? splitFor.currency_code : adding?.currency ?? printedBill?.currency_code)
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
          onAddItems={settling.order_id && cart.length === 0 && !adding ? () => void startAdding(settling) : undefined}
          onRemoveItems={
            settling.order_id && cart.length === 0 && !adding
              ? () => {
                  setRemoving({ bill: settling, back: "settle" });
                  setSettling(null);
                  setSettleError(null);
                }
              : undefined
          }
          onCancel={() => {
            if (busy) return;
            setSettling(null);
            setSettleError(null);
          }}
        />
      ) : null}

      {removing ? (
        <RemoveItemsSheet
          bill={removing.bill}
          role={role}
          onDone={itemsRemoved}
          onClose={(changed) => {
            const { bill, back } = removing;
            setRemoving(null);
            if (changed) void refreshUnpaid();
            else if (back === "settle") setSettling(bill);
            searchRef.current?.focus();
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
  money,
  onPrint,
  onDismiss,
}: {
  sale: LastSale;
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
    headline = `Bill printed · ${amount} — waiting for payment`;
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

/**
 * **More ▾** under the tiles (quick-bill.md § Discount and split pay): rare actions one tap
 * deeper. Opens upwards; Esc or a tap outside closes it.
 */
function MoreMenu({
  disabled,
  items,
}: {
  disabled: boolean;
  items: { label: string; hint: string; disabled?: boolean; onSelect: () => void }[];
}) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const listId = useId();

  useEffect(() => {
    if (!open) return;
    function onDown(e: globalThis.PointerEvent) {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false);
    }
    // Document listeners run before the page's window shortcuts, so Esc closes only the menu.
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
      }
    }
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  return (
    <div className="qr-more" ref={wrapRef}>
      <button
        type="button"
        className={`btn btn-ghost qr-more__btn${open ? " is-active" : ""}`}
        aria-expanded={open}
        aria-controls={listId}
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
      >
        More <span aria-hidden="true">▾</span>
      </button>
      {open ? (
        <div className="qr-more__pop" id={listId} role="region" aria-label="More actions">
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              className="qr-more__item"
              disabled={item.disabled}
              onClick={() => {
                setOpen(false);
                item.onSelect();
              }}
            >
              <strong>{item.label}</strong>
              <small>{item.hint}</small>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** "12:41 pm" in the device's locale (receipt preview meta row). */
function clockText(ms: number): string {
  return new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** Line icons for the Print / Cash / UPI tiles (decorative). */
function TileIcon({ name }: { name: "print" | "cash" | "upi" }) {
  return (
    <svg className="qr-tile__icon" viewBox="0 0 24 24" aria-hidden="true">
      {name === "print" ? (
        <path d="M6 9V3h12v6M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2M6 14h12v7H6z" />
      ) : name === "cash" ? (
        <>
          <rect x="2" y="6" width="20" height="12" rx="2" />
          <circle cx="12" cy="12" r="3" />
          <path d="M6 10v4M18 10v4" />
        </>
      ) : (
        <>
          <rect x="3" y="3" width="7" height="7" rx="1" />
          <rect x="14" y="3" width="7" height="7" rx="1" />
          <rect x="3" y="14" width="7" height="7" rx="1" />
          <path d="M14 14h3v3h-3zM21 14v.01M14 21h.01M17 21h4v-4" />
        </>
      )}
    </svg>
  );
}

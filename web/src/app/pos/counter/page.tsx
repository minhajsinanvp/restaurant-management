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
import { BillEditFields } from "@/components/pos/BillEditFields";
import { QuickReceipt } from "@/components/pos/QuickReceipt";
import { ShortcutHelp } from "@/components/pos/ShortcutHelp";
import { SplitPaySheet } from "@/components/pos/SplitPaySheet";
import { ParcelContactFields, ParcelContactLine } from "@/components/pos/ParcelContact";
import { UnpaidBillsMenu, unpaidBillTitle } from "@/components/pos/UnpaidBills";
import { applyAvailability, isUnavailable, unavailableItemId } from "@/lib/menuAvailability";
import {
  APPROVAL_HEADER,
  isApprovalCancelled,
  promptManagerApproval,
  withManagerApproval,
} from "@/lib/managerApproval";
import { formatCurrency, moneyUnits } from "@/lib/money";
import { ApiError } from "@/lib/pos/api";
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
import { billAge } from "@/lib/pos/billAge";
import { billPicture, loadEditTarget, loadOpenBill, useBillEdit } from "@/lib/pos/billEdit";
import { preBillStamp, usePreBillSlip, type PreBillSlip, type SlipStampTone } from "@/lib/pos/preBillSlip";
import {
  postQuickSale,
  preBillJobId,
  printOnBillPrinter,
  settleBill,
  type UnpaidBill,
} from "@/lib/pos/quickSale";
import { stepKeep, type RemovableLine } from "@/lib/pos/removeItems";
import type { CatalogCategory, Invoice, KitchenNote, MenuItem, Order } from "@/lib/pos/types";
import { PROMOTED, usePromotedItems } from "@/lib/pos/promoted";
import { openingCategory, TOP_SELLERS, useTopSellers } from "@/lib/pos/topSellers";
import { useUnpaidBills } from "@/lib/pos/unpaidBills";
import { NO_CONTACT, phoneError, type ParcelContact } from "@/lib/pos/parcelContact";
import { usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";
import { isManagerRole } from "@/lib/roles";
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
  /** A bill picked from Unpaid bills: its `pre_bill_printed_at` was set (the stamp until its
   * slip is known). */
  wasPrinted?: boolean;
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
  /** Picked from Unpaid bills (quick-bill.md § Unpaid bills): the panel shows this bill, with
   * the total / paid / due the server gave when it opened. */
  opened?: UnpaidBill;
};

/** Who the Split pay sheet pays: the cart, the printed bill on the panel or the Edit items bill. */
type SplitTarget = "cart" | "printed" | "editing";

/**
 * The new bill put aside while a bill from Unpaid bills is on the panel (quick-bill.md § Unpaid
 * bills): it comes back as it was, with its discount, the manager's approval and the sale key.
 */
type ParkedBill = {
  cart: QuickCartLine[];
  parcel: boolean;
  /** Takeaway's customer name + phone (takeaway-tokens.md § Parcel contact). */
  contact: ParcelContact;
  discount: QuickDiscount | null;
  approval: { key: string; token: string } | null;
  key: string | null;
  keySent: boolean;
  serverTotal: string | null;
  given: string;
};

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

/** How the slip and Edit items name an unpaid bill: "Token 6", else its table / order number. */
function billInfo(bill: UnpaidBill, currency: string) {
  return {
    orderId: bill.order_id ?? "",
    token: bill.token_number ? `Token ${bill.token_number}` : bill.label || bill.order_number || "Bill",
    title: unpaidBillTitle(bill),
    takeaway: bill.label === QUICK_TAKEAWAY_LABEL,
    currency: bill.currency_code || currency,
  };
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
  /** Takeaway's customer name + phone (takeaway-tokens.md § Parcel contact); sent only with Takeaway. */
  const [contact, setContact] = useState<ParcelContact>(NO_CONTACT);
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
  /** "Bill sent to the printer." after Print / Reprint on request; clears itself. */
  const [printNote, setPrintNote] = useState<string | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);

  const [pickItem, setPickItem] = useState<MenuItem | null>(null);
  const [pickQtys, setPickQtys] = useState<Record<string, number>>({});

  /** A bill picked from Unpaid bills while its rows load (the panel says "Opening …"). */
  const [opening, setOpening] = useState<UnpaidBill | null>(null);
  /** The new bill put aside while a bill from Unpaid bills is on the panel. */
  const [parked, setParked] = useState<ParkedBill | null>(null);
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
    lastSale?.action === "bill" &&
    lastSale.invoice &&
    (lastSale.order || lastSale.opened?.order_id) &&
    lastSale.snapshot &&
    !lastSale.offline
      ? lastSale
      : null;
  const billSlip = usePreBillSlip({
    orderId: slipSale?.order?.id ?? slipSale?.opened?.order_id ?? "",
    invoiceId: slipSale?.invoice?.id ?? null,
    enabled: session.ready && !!session.token,
    onDone: () => void refreshUnpaid(),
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
    // The next bill's first item hides the last bill's line (it stays in Unpaid bills / history).
    if (!editing && cart.length === 0 && next.length > 0) setLastSale(null);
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

  /** Name / phone are in the sale body too: a new attempt, like Eat here / Takeaway. */
  function changeContact(next: ParcelContact) {
    setContact(next);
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
   * Edit items on a printed bill (quick-bill.md § Edit items on a printed bill), shared with the
   * ticket: the cart holds the new rows while it is on.
   */
  const edit = useBillEdit({ newLines: cart, settings, taxEnabled, selfApproves });
  const editing = edit.editing;
  const editEstimate = edit.estimate;
  const editTotals = editEstimate?.totals ?? null;
  const editChanged = edit.changed;
  const editEmpty = edit.empty;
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
    changeCart(addToCart(menuTapCart(), cartEntryForItem(item)));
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
    const sizes = item.variants.length > 1 ? item.variants.filter((v) => (pickQtys[v.id] ?? 0) > 0) : null;
    if (sizes?.length === 0) {
      setError("Set quantity on at least one size");
      return;
    }
    let next = menuTapCart();
    if (sizes) {
      for (const v of sizes) next = addToCart(next, cartEntryFromSheet(item, v.id, optionIds, kitchenNote), pickQtys[v.id]);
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
    const contactProblem = parcel ? phoneError(contact.phone) : null;
    if (contactProblem) {
      setError(contactProblem);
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
      contact,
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
      setContact(NO_CONTACT);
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
   * Pay what is due on the bill on the panel and close it: the bill just printed with Print
   * bill, one picked from Unpaid bills, or the Edit items bill once saved.
   */
  async function settle(method: QuickPayMethod, bill: UnpaidBill, split?: QuickSplit) {
    if (busy) return;
    // A split is a different request body: its own key, so it never replays a one-method try.
    const attempt = `${bill.id}${split ? ":split" : ""}`;
    if (settleKey.current?.id !== attempt) settleKey.current = { id: attempt, key: newClientUuid() };
    const change = method === "cash" && !split ? changeDue(bill.amount_due, given) : null;
    /** 409 total_changed: what to say once the panel shows the bill again. */
    let changed: string | null = null;
    setBusy(true);
    setError(null);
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
      setGiven("");
      setShowGiven(false);
      searchRef.current?.focus();
      settleKey.current = null;
      dropUnpaid(bill.id);
      if (data) void refreshUnpaid();
    } catch (err) {
      if (err instanceof ApiError && err.code === "total_changed") {
        void refreshUnpaid();
        const real = changedTotal(err.details);
        changed = `This bill changed — due is now ${real ? money(real, bill.currency_code) : "different"}. Check it and tap again.`;
      } else {
        if (err instanceof ApiError && err.status === 409) void refreshUnpaid();
        setError(err instanceof ApiError ? err.message : "Payment failed — try again");
      }
    } finally {
      setBusy(false);
    }
    // Someone changed it on a ticket: the panel shows it again with its rows and what is due now.
    if (changed) await openBill(bill, changed);
  }

  /**
   * A bill picked from Unpaid bills goes on the panel, drawn as the printed bill with its rows
   * (quick-bill.md § Unpaid bills). A half-made new bill is parked first; it comes back once this
   * one is paid or left (New bill / Esc), and a menu tap carries on with it.
   */
  function showUnpaid(bill: UnpaidBill) {
    if (busy) return;
    if (editing) {
      if (editChanged) {
        setError(`Save or cancel the changes on ${editing.token} first.`);
        return;
      }
      edit.end();
    }
    if (cart.length > 0) {
      // Only one bill waits aside (a parked one is already back in the cart by now).
      if (parked) return;
      park();
    }
    void openBill(bill);
  }

  /** Load an open bill's rows onto the panel (`note`: shown above it, e.g. why it reloaded). */
  async function openBill(bill: UnpaidBill, note?: string) {
    setBusy(true);
    setOpening(bill);
    setError(note ?? null);
    try {
      const open = await loadOpenBill(bill.id, billInfo(bill, currency));
      if (!open) {
        setLastSale(null);
        dropUnpaid(bill.id);
        void refreshUnpaid();
        setError(`${unpaidBillTitle(bill)} was already paid or cancelled.`);
        return;
      }
      const { invoice, target } = open;
      const picture = billPicture(target, settings, taxEnabled);
      setLastSale({
        action: "bill",
        method: null,
        total: invoice.total,
        currency: target.currency,
        change: null,
        invoice,
        order: null,
        offline: false,
        opened: {
          ...bill,
          total: invoice.total,
          amount_paid: invoice.amount_paid ?? bill.amount_paid,
          amount_due: invoice.amount_due ?? bill.amount_due,
          currency_code: target.currency,
        },
        snapshot: {
          lines: target.lines,
          totals: picture.totals,
          parcel: target.takeaway,
          // Service charge, line discounts …: the device's GST split is off, so show the total only.
          serverTotal: !picture.exact,
          printedAt: Date.parse(bill.created_at) || Date.now(),
          wasPrinted: !!invoice.pre_bill_printed_at,
          discountLabel: target.discount
            ? `Discount ${quickDiscountShort(target.discount, money)} · ${target.discount.reason}`
            : undefined,
        },
      });
      setGiven("");
      setShowGiven(false);
      searchRef.current?.focus();
    } catch (err) {
      const offline = err instanceof ApiError && (err.status === 0 || err.code === "network_error");
      setError(
        offline
          ? "You're offline — opening an unpaid bill needs a connection."
          : err instanceof ApiError
            ? err.message
            : "Could not open the bill — check your connection",
      );
    } finally {
      setOpening(null);
      setBusy(false);
    }
  }

  /** Put the half-made bill aside: its rows, order type, discount (and PIN), sale key, cash given. */
  function park() {
    setParked({
      cart,
      parcel,
      contact,
      discount,
      approval: discountApproval.current,
      key: saleKey.current,
      keySent: saleKeySent.current,
      serverTotal,
      given,
    });
    setCart([]);
    setParcel(false);
    setContact(NO_CONTACT);
    setDiscount(null);
    discountApproval.current = null;
    saleKey.current = null;
    saleKeySent.current = false;
    setServerTotal(null);
    setGiven("");
    setShowGiven(false);
  }

  /** The parked bill back as it was; its rows (null when nothing is parked). */
  function unpark(): QuickCartLine[] | null {
    const p = parked;
    if (!p) return null;
    setParked(null);
    setCart(p.cart);
    setParcel(p.parcel);
    setContact(p.contact);
    setDiscount(p.discount);
    discountApproval.current = p.approval;
    saleKey.current = p.key;
    saleKeySent.current = p.keySent;
    setServerTotal(p.serverTotal);
    setGiven(p.given);
    return p.cart;
  }

  /** What a menu tap adds to: the cart, or the parked bill when an unpaid bill is on the panel. */
  function menuTapCart(): QuickCartLine[] {
    if (!editing && cart.length === 0 && parked) return unpark() ?? cart;
    return cart;
  }

  /**
   * The bill just printed with Print bill, or one picked from Unpaid bills, while no new bill is
   * started: the panel shows it and Cash / UPI / Card settle it (quick-bill.md "After Print bill").
   */
  const printedBill: UnpaidBill | null =
    !editing && cart.length === 0 && lastSale?.action === "bill" && lastSale.invoice && lastSale.snapshot && !lastSale.offline
      ? lastSale.opened ?? {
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

  // The parked bill comes back once the panel is free: the unpaid bill paid, or left with New
  // bill / Esc (it stays in Unpaid bills), or it could not be opened.
  const panelFree = !editing && !printedBill && cart.length === 0 && !busy && !opening;
  const unparkRef = useRef(unpark);
  useEffect(() => {
    unparkRef.current = unpark;
  });
  useEffect(() => {
    if (panelFree && parked) unparkRef.current();
  }, [panelFree, parked]);

  // `?settle=<id>`: once the menu (shop settings) and the list are in, that bill goes on the
  // panel; gone (paid meanwhile) → nothing.
  const showUnpaidRef = useRef(showUnpaid);
  useEffect(() => {
    showUnpaidRef.current = showUnpaid;
  });
  useEffect(() => {
    const id = settleAsk.current;
    if (!id || !loaded) return;
    const bill = unpaid.find((b) => b.id === id);
    if (bill) {
      settleAsk.current = null;
      showUnpaidRef.current(bill);
    } else if (unpaidLoaded) {
      settleAsk.current = null;
    }
  }, [loaded, unpaid, unpaidLoaded]);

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

  /** Split pay sheet for what Cash / UPI would pay now (F7). */
  function openSplit() {
    if (busy || !canPay) return;
    setSplitFor(editing ? "editing" : printedBill ? "printed" : "cart");
  }

  /** Split pay sheet → Pay: the sheet closes; errors show where that payment's errors always do. */
  function paySplit(split: QuickSplit) {
    setSplitFor(null);
    void pay("cash", split);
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
      const target = await loadEditTarget(bill.id, billInfo(bill, currency));
      if (!target) {
        setError("This bill was already paid or cancelled — start a new bill.");
        void refreshUnpaid();
        return;
      }
      edit.begin(target);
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

  function cancelEditing() {
    edit.end();
    changeCart([]);
    setGiven("");
    setShowGiven(false);
  }

  /** − / + / bin on a bill row: what stays changes, so the save is a new attempt. */
  function setEditRow(key: string, next: (line: RemovableLine, kept: number) => number) {
    if (busy || !edit.setRow(key, next)) return;
    newAttempt();
    setError(null);
  }

  /**
   * Save the edit (`quick-edit`, lib/pos/billEdit.ts): new rows and rows taken off in one go; the
   * panel then shows the updated bill.
   */
  async function saveEdit(printPreBill: boolean): Promise<{ order: Order; invoice: Invoice } | null> {
    const target = editing;
    if (!target || busy) return null;
    const key = currentSaleKey();
    setBusy(true);
    setError(null);
    try {
      const out = await edit.save(printPreBill, key);
      if (!out.ok) {
        if (out.sent) saleKeySent.current = true;
        // Refused: nothing was saved, so the next try is a new attempt (a new key).
        if (out.refused) newAttempt();
        if (out.closed) void refreshUnpaid();
        if (out.err) markUnavailableFrom(out.err);
        if (out.error) setError(out.error);
        return null;
      }
      saleKeySent.current = true;
      const res = out.saved;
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
          lines: res.lines,
          totals: res.totals,
          parcel: target.takeaway,
          // Discounts on the bill: the device's GST split is only an estimate, so hide it.
          serverTotal: !res.exact || moneyUnits(res.totals.total) !== moneyUnits(res.invoice.total),
          printedAt: Date.now(),
          printed: printPreBill,
          jobId: printPreBill ? res.preBillJobId : undefined,
          discountLabel: target.discount
            ? `Discount ${quickDiscountShort(target.discount, money)} · ${target.discount.reason}`
            : undefined,
        },
      });
      changeCart([]);
      if (printPreBill) {
        setGiven("");
        setShowGiven(false);
        if (res.preBillJobId) billSlip.watch(res.preBillJobId, res.invoice.id);
      }
      void refreshUnpaid();
      searchRef.current?.focus();
      return res;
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

  /** Promoted chip and tiles (promote-item.md § Web POS), shared with the ticket. Never opens on it. */
  const promo = usePromotedItems(menu, session.ready && !!session.token);
  const promotedCount = promo.promotedItems.length;
  const canPromote = isManagerRole(role);
  useEffect(() => {
    if (promotedCount === 0 && category === PROMOTED) setCategory("all");
  }, [promotedCount, category]);

  function pickCategory(next: string) {
    categoryPicked.current = true;
    setCategory(next);
  }

  // Search looks through the whole menu (short code, first letters, word, name); without it, the chip.
  const shownMenu = useMemo(() => {
    if (query.trim()) return searchMenu(menu, query, topRank);
    if (category === PROMOTED) return promo.promotedItems;
    if (category === TOP_SELLERS) return topItems;
    if (category === "all") return menu;
    return menu.filter((item) => item.category_name === category);
  }, [menu, category, query, topItems, topRank, promo.promotedItems]);

  /** Tap / hold / right-click on a menu card or row (same behaviour for both looks). */
  function itemPress(item: MenuItem, inCart: number) {
    return {
      type: "button" as const,
      disabled: busy || isUnavailable(item),
      "aria-label": `${item.name}${promo.promotedIds.has(item.id) ? ", promoted" : ""}, ${priceHint(item)}${inCart ? `, ${inCart} in bill` : ""}`,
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
  /** The bill on the panel came from Unpaid bills (not printed here just now). */
  const opened = printedBill ? lastSale?.opened ?? null : null;
  const panelToken = opened ? billInfo(opened, currency).token : tokenText(lastSale?.order) ?? "Bill";
  const openedAge = opened ? billAge(opened.created_at, now) : "";
  const parkedTotal = parked
    ? parked.serverTotal ?? estimateQuickTotal(parked.cart, taxCtx, { parcel: parked.parcel, discount: parked.discount }).total
    : null;

  return (
    <div className="app-shell app-shell--quick">
      <OfflineBanner />
      <PosTopBar
        onHelp={() => setHelpOpen(true)}
        onNote={setPrintNote}
        onError={setError}
      >
        <UnpaidBillsMenu bills={unpaid} now={now} disabled={busy} money={money} onPick={showUnpaid} />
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
              {promotedCount > 0 ? (
                <button
                  type="button"
                  className={`quick-cat quick-cat--promo${category === PROMOTED ? " is-active" : ""}`}
                  aria-pressed={category === PROMOTED}
                  aria-label={`Promoted, ${promotedCount} ${promotedCount === 1 ? "item" : "items"}`}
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
                        const promoted = promo.promotedIds.has(item.id);
                        const inCart = qtyByItem.get(item.id) ?? 0;
                        const choice = item.variants.length > 1 ? "Sizes" : quickAddNeedsSheet(item) ? "Options" : null;
                        return (
                          <button
                            key={item.id}
                            className={`menu-row${unavailable ? " is-unavailable" : ""}${promoted ? " is-promoted" : ""}${inCart ? " is-in-cart" : ""}`}
                            {...itemPress(item, inCart)}
                          >
                            {inCart ? (
                              <span className="menu-row__qty" aria-hidden="true">
                                {inCart}
                              </span>
                            ) : null}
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
                  {shownMenu.map((item) => {
                    const unavailable = isUnavailable(item);
                    const promoted = promo.promotedIds.has(item.id);
                    const inCart = qtyByItem.get(item.id) ?? 0;
                    // A price range already says "sizes"; Options tells a tap opens the sheet.
                    const options = item.variants.length <= 1 && quickAddNeedsSheet(item);
                    return (
                      <button
                        key={item.id}
                        className={`menu-tile${unavailable ? " is-unavailable" : ""}${promoted ? " is-promoted" : ""}${inCart ? " is-in-cart" : ""}`}
                        {...itemPress(item, inCart)}
                      >
                        <PosThumb className="menu-tile__img" src={item.image_url} fallback={null} />
                        {promoted ? <span className="menu-tile__promo">Promoted</span> : null}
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
            <p className="muted quick-menu__hint">
              Tap adds one · hold (or right-click) for size, options{canPromote ? ", a note or Promote" : " or a note"}.
            </p>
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

              {parked ? (
                <ParkedStrip
                  count={cartCount(parked.cart)}
                  total={money(parkedTotal)}
                  busy={busy}
                  editing={!!editing}
                  onResume={() => setLastSale(null)}
                />
              ) : null}

              {/* No band above a printed bill or Edit items: the slip says it (token, time, stamp,
                  Edit items / Cancel), so its rows get the height. */}
              {printedBill && lastSale?.snapshot ? (
                <h2 id="quick-cart-title" className="sr-only">
                  {panelToken} · waiting for payment
                </h2>
              ) : editing ? (
                <h2 id="quick-cart-title" className="sr-only">
                  Editing {editing.token}
                </h2>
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
                  {/* Takeaway: who to call when it is ready (takeaway-tokens.md § Parcel contact). */}
                  {parcel ? (
                    <ParcelContactFields value={contact} disabled={busy} onChange={changeContact} compact />
                  ) : null}
                </div>
              )}

              {printedBill && lastSale?.snapshot ? (
                <ParcelContactLine contact={lastSale.opened ?? lastSale.order ?? {}} className="pc-line--panel" />
              ) : null}

              {printedBill && lastSale?.snapshot ? (
                <QuickReceipt
                  shopName={shopName}
                  meta={[
                    panelToken,
                    lastSale.snapshot.parcel || lastSale.order?.table_label === QUICK_TAKEAWAY_LABEL ? "Takeaway" : "Eat here",
                    // A bill from Unpaid bills: when it was made, and how long it has waited.
                    `${clockText(lastSale.snapshot.printedAt)}${opened && openedAge !== "now" ? ` · ${openedAge}` : ""}`,
                  ]}
                  lines={lastSale.snapshot.lines}
                  totals={lastSale.snapshot.totals}
                  totalText={money(lastSale.total, lastSale.currency)}
                  taxLabel={opened ? (lastSale.invoice?.prices_include_tax ? "GST (included)" : "GST") : taxLabel}
                  showTax={!lastSale.snapshot.serverTotal}
                  discountLabel={lastSale.snapshot.discountLabel}
                  paidDue={
                    opened && moneyUnits(opened.amount_paid) > 0
                      ? {
                          paid: money(opened.amount_paid, opened.currency_code),
                          due: money(opened.amount_due, opened.currency_code),
                        }
                      : undefined
                  }
                  money={money}
                  printed
                  {...slipStampProps(slipStamp(lastSale.snapshot, billSlip.slip))}
                  busy={busy}
                  onOpen={printedBill.order_id ? () => void startEditing(printedBill) : undefined}
                />
              ) : editing && editEstimate ? (
                <QuickReceipt
                  shopName={shopName}
                  meta={[editing.token, editing.takeaway ? "Takeaway" : "Eat here", mounted ? clockText(now) : ""]}
                  fixedLines={editing.lines}
                  editHead={{ onCancel: cancelEditing }}
                  fixedEdit={{
                    kept: edit.kept,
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
                  emptyText={opening ? `Opening ${unpaidBillTitle(opening)}…` : "Tap items to start a bill."}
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
              <BillEditFields
                edit={edit}
                busy={busy}
                money={money}
                emptyNote={
                  editing ? (
                    <>
                      That is every item. To cancel the whole bill,{" "}
                      <Link href={`/pos/ticket/${editing.orderId}`}>open the ticket</Link> and cancel the order.
                    </>
                  ) : null
                }
                onInput={() => {
                  newAttempt();
                  setError(null);
                }}
                onPinEnter={() => void saveEdit(true)}
              />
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
                  <>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => setLastSale(null)}
                      aria-keyshortcuts="Escape"
                      title={parked ? "The bill stays in Unpaid bills; the parked bill comes back" : "The bill stays in Unpaid bills"}
                    >
                      New bill <span className="kbd-hint" aria-hidden="true">Esc</span>
                    </button>
                    <MoreMenu
                      disabled={busy}
                      items={[
                        ...(printedBill.order_id
                          ? [
                              {
                                label: "Open ticket",
                                hint: "Move, merge or cancel the order",
                                onSelect: () => router.push(`/pos/ticket/${printedBill.order_id}`),
                              },
                            ]
                          : []),
                        {
                          label: "Show bill",
                          hint: "The bill page, to print from the browser",
                          onSelect: () => router.push(`/pos/receipt/${printedBill.id}`),
                        },
                      ]}
                    />
                  </>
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
            {editing ? "Editing" : opened ? panelToken : printedBill ? "Printed bill" : `${count} item${count === 1 ? "" : "s"}`}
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
          promote={
            canPromote
              ? { promotion: promo.promotionOf(pickItem), onChange: (next) => promo.setPromoted(pickItem.id, next) }
              : null
          }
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
          title={opened ? `Split pay · ${unpaidBillTitle(opened)}` : "Split pay"}
          total={payTotal ?? "0"}
          money={(v) => money(v, editing?.currency ?? printedBill?.currency_code)}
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
            setContact(NO_CONTACT);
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

/** Result of the last sale on one line: total · method · token · change, with Print / Show bill. */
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
    headline = `${who} ${amount} ${sale.split ?? (sale.method ? METHOD_LABEL[sale.method] : "")}`.trim();
  }
  const paid = !sale.offline && sale.action === "pay";
  const billNo = paid && sale.invoice ? `Bill ${sale.invoice.number}` : null;
  const note = sale.printSkipped ? "No slip printed — tap Print if the guest wants the bill." : null;
  // One thin line (quick-bill.md § Printing when a bill is paid), so the next bill gets the
  // height: the bill number and the no-slip note live in its tooltip and screen-reader text.
  const extra = [billNo, note].filter(Boolean).join(". ");
  return (
    <div
      className={`quick-last${sale.offline ? " is-offline" : ""}`}
      role="status"
      title={[headline, token, billNo, note].filter(Boolean).join(" · ")}
    >
      <p className="quick-last__text">
        <strong>
          {paid ? <span aria-hidden="true">✓ </span> : null}
          {token ? `${headline} · ${token}` : headline}
        </strong>
        {sale.change ? (
          <span className="quick-last__change">
            Return <strong>{money(sale.change, sale.currency)}</strong>
          </span>
        ) : null}
        {extra ? <span className="sr-only">{extra}</span> : null}
      </p>
      <div className="quick-last__actions">
        {sale.invoice && !sale.offline ? (
          sale.printSkipped ? (
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => onPrint(sale.invoice!.id)}
              title="No slip printed — print the bill for the guest"
            >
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
  if (slip?.state === "sending" || snapshot.jobId) {
    return of(preBillStamp(slip?.state === "sending" ? slip : { state: "sending", error: "" }));
  }
  // A bill from Unpaid bills with no slip on record (no bill printer): printed only if the server says so.
  if (snapshot.wasPrinted === false) return { stamp: "Not printed", stampSub: "Tap Reprint", tone: "failed" };
  return of(preBillStamp({ state: "printed", error: "" }));
}

/**
 * The new bill parked while an unpaid bill is on the panel, on one thin line: it comes back by
 * itself once that bill is paid or left; **Bring back** leaves it now (it stays in Unpaid bills).
 */
function ParkedStrip({
  count,
  total,
  busy,
  editing,
  onResume,
}: {
  count: number;
  total: string;
  busy: boolean;
  /** Edit items is open: save or cancel it first. */
  editing: boolean;
  onResume: () => void;
}) {
  return (
    <div className="quick-last quick-parked" role="status">
      <p className="quick-last__text">
        <strong>
          New bill parked · {count} item{count === 1 ? "" : "s"} · {total}
        </strong>
        <span>comes back after this bill</span>
      </p>
      <div className="quick-last__actions">
        <button
          type="button"
          className="btn btn-ghost"
          disabled={busy || editing}
          onClick={onResume}
          title={editing ? "Save or cancel Edit items first" : "Leave this bill in Unpaid bills and carry on with the new bill"}
        >
          Bring back
        </button>
      </div>
    </div>
  );
}

function slipStampProps(s: SlipStamp) {
  return { stamp: s.stamp, stampSub: s.stampSub, stampTone: s.tone };
}

/** "12:41 pm" in the device's locale (receipt preview meta row). */
function clockText(ms: number): string {
  return new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}


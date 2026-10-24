"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { FullscreenButton } from "@/components/FullscreenButton";
import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import type { ModuleKey } from "@/lib/admin/planModules";
import { AddItemSheet, SINGLE_QTY_KEY } from "@/components/pos/AddItemSheet";
import { CashGiven } from "@/components/pos/CashGiven";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PosThumb } from "@/components/pos/PosThumb";
import { PrinterStatusPill } from "@/components/pos/PrinterStatusPill";
import { ShortcutHelp } from "@/components/pos/ShortcutHelp";
import { SettleSheet, UnpaidBills, unpaidBillTitle } from "@/components/pos/UnpaidBills";
import { applyAvailability, isUnavailable, unavailableItemId } from "@/lib/menuAvailability";
import { formatCurrency, moneyUnits, multiplyMoney } from "@/lib/money";
import { APP_MODULE, hasPlanFeature } from "@/lib/planGates";
import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { loadCache, saveCache } from "@/lib/pos/offline/cache";
import { newClientUuid } from "@/lib/pos/offline/outbox";
import {
  addToCart,
  buildQuickSaleBody,
  cartCount,
  cartEntryForItem,
  cartEntryFromSheet,
  changeDue,
  changedTotal,
  estimateQuickTotal,
  quickAddNeedsSheet,
  roleCanBill,
  savePosHome,
  setCartQty,
  type QuickCartLine,
  type QuickPayMethod,
  type QuickSaleAction,
  type QuickTaxContext,
} from "@/lib/pos/quickBill";
import { listUnpaidBills, postQuickSale, settleBill, type UnpaidBill } from "@/lib/pos/quickSale";
import { clearSession } from "@/lib/pos/session";
import type { CatalogCategory, Invoice, KitchenNote, MenuItem, Order } from "@/lib/pos/types";
import { usePosSession } from "@/lib/pos/usePosSession";
import { staffLabel } from "@/lib/staffLabel";
import { QUICK_KEYS, QUICK_SHORTCUT_HELP, useShortcuts } from "@/lib/ui/shortcuts";
import { usePolling } from "@/lib/ui/usePolling";

/** Unpaid bills refresh while visible (same pace as the floor). */
const UNPAID_POLL_MS = 8000;
/** A press this long on a tile opens the add-item sheet (qty, size, options, note). */
const LONG_PRESS_MS = 500;
/** Shop switches the total depends on, kept per device so the total still works offline. */
const SETTINGS_CACHE_KEY = "meelmate.pos.quick_settings";

type ShopSettings = QuickTaxContext & {
  waiters_can_bill?: boolean;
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
  const [helpOpen, setHelpOpen] = useState(false);

  const [pickItem, setPickItem] = useState<MenuItem | null>(null);
  const [pickQtys, setPickQtys] = useState<Record<string, number>>({});

  const [unpaid, setUnpaid] = useState<UnpaidBill[]>([]);
  const [unpaidOff, setUnpaidOff] = useState(false);
  const [settling, setSettling] = useState<UnpaidBill | null>(null);
  const [settleError, setSettleError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());

  /** One key per sale attempt: a retry of the same cart can never sell twice. */
  const saleKey = useRef<string | null>(null);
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
      setMenu(items.filter(Boolean));
      setCategories([...cats].sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0)));
      if (prefs) {
        const s: ShopSettings = {
          currency_code: prefs.currency_code || items[0]?.currency_code || "INR",
          tax_regime: prefs.tax_regime,
          prices_include_tax: !!prefs.prices_include_tax,
          packing_charge_enabled: !!prefs.packing_charge_enabled,
          waiters_can_bill: prefs.waiters_can_bill !== false,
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

  // ---- cart -------------------------------------------------------------------------

  function changeCart(next: QuickCartLine[]) {
    setCart(next);
    setServerTotal(null);
    saleKey.current = null;
    setError(null);
  }

  /** Eat here / parcel changes the body (packing), so it is a new sale attempt too. */
  function changeParcel(next: boolean) {
    setParcel(next);
    setServerTotal(null);
    saleKey.current = null;
  }

  const localTotals = useMemo(
    () => estimateQuickTotal(cart, settings ?? { currency_code: currency }, { parcel }),
    [cart, settings, currency, parcel],
  );
  const total = serverTotal ?? localTotals.total;
  const count = cartCount(cart);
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

  async function sell(action: QuickSaleAction, method?: QuickPayMethod) {
    if (busy || cart.length === 0) return;
    if (action !== "hold" && !canBill) {
      setError("Your role can't take payments in this shop. Ask a cashier or manager.");
      return;
    }
    const key = saleKey.current ?? newClientUuid();
    saleKey.current = key;
    const shownTotal = total;
    const change = action === "pay" && method === "cash" ? changeDue(shownTotal, given) : null;
    setBusy(true);
    setError(null);
    try {
      const res = await postQuickSale(
        buildQuickSaleBody(cart, {
          clientUuid: key,
          action,
          method,
          expectedTotal: shownTotal,
          parcel,
        }),
      );
      const data = "queued" in res && res.queued ? null : res.data;
      if (action === "hold") {
        if (data) router.push(`/pos/ticket/${data.order.id}`);
        return;
      }
      setLastSale({
        action: action as Exclude<QuickSaleAction, "hold">,
        method: action === "pay" ? method ?? "cash" : null,
        total: data?.invoice?.total ?? shownTotal,
        currency: data?.invoice?.currency_code || currency,
        change,
        invoice: data?.invoice ?? null,
        order: data?.order ?? null,
        offline: !data,
      });
      changeCart([]);
      setGiven("");
      setParcel(false);
      if (action === "bill" && data) void refreshUnpaid();
      searchRef.current?.focus();
    } catch (err) {
      if (err instanceof ApiError && err.code === "total_changed") {
        const real = changedTotal(err.details);
        if (real) {
          setServerTotal(real);
          setError(`Total is now ${money(real)} (prices changed) — tell the customer, then tap again.`);
          return;
        }
      }
      markUnavailableFrom(err);
      if (action === "hold" && err instanceof ApiError && (err.status === 0 || err.code === "network_error")) {
        setError("You're offline — Open as ticket needs a connection. Use Cash / UPI, or try again online.");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Sale failed — try again");
    } finally {
      setBusy(false);
    }
  }

  async function settle(method: QuickPayMethod) {
    const bill = settling;
    if (!bill || busy) return;
    if (settleKey.current?.id !== bill.id) settleKey.current = { id: bill.id, key: newClientUuid() };
    setBusy(true);
    setSettleError(null);
    try {
      const res = await settleBill({
        invoiceId: bill.id,
        method,
        expectedDue: bill.amount_due,
        clientUuid: settleKey.current.key,
      });
      const data = "queued" in res && res.queued ? null : res.data;
      setLastSale({
        action: "pay",
        method,
        total: data?.total ?? bill.total,
        currency: bill.currency_code || currency,
        change: null,
        invoice: data,
        order: null,
        offline: !data,
        settledTitle: unpaidBillTitle(bill),
      });
      setSettling(null);
      settleKey.current = null;
      setUnpaid((prev) => prev.filter((b) => b.id !== bill.id));
      if (data) void refreshUnpaid();
    } catch (err) {
      if (err instanceof ApiError && err.code === "total_changed") {
        void refreshUnpaid();
        const real = changedTotal(err.details);
        setSettling((prev) => (prev && real ? { ...prev, amount_due: real } : prev));
        setSettleError(`This bill changed — due is now ${real ? money(real, bill.currency_code) : "different"}. Tap again.`);
        return;
      }
      if (err instanceof ApiError && err.status === 409) {
        void refreshUnpaid();
      }
      setSettleError(err instanceof ApiError ? err.message : "Payment failed — try again");
    } finally {
      setBusy(false);
    }
  }

  useShortcuts(
    {
      [QUICK_KEYS.search]: () => {
        searchRef.current?.focus();
        searchRef.current?.select();
      },
      [QUICK_KEYS.help]: () => setHelpOpen(true),
      [QUICK_KEYS.helpAlt]: () => setHelpOpen(true),
      [QUICK_KEYS.cash]: () => void sell("pay", "cash"),
      [QUICK_KEYS.upi]: () => void sell("pay", "upi"),
      [QUICK_KEYS.printBill]: () => void sell("bill"),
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

  const shownMenu = useMemo(() => {
    const q = query.trim().toLowerCase();
    return menu.filter((item) => {
      if (category !== "all" && item.category_name !== category) return false;
      if (q && !item.name.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [menu, category, query]);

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
          <PrinterStatusPill />
          <Link className="btn btn-ghost" href="/pos/floor" onClick={() => savePosHome("floor")}>
            {has("tables.floor") ? "Floor" : "Open tickets"}
          </Link>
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

        <UnpaidBills
          bills={unpaid}
          now={now}
          disabled={busy}
          money={money}
          onPick={(b) => {
            setSettleError(null);
            setSettling(b);
          }}
        />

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
                    }
                  }}
                />
              </label>
            </div>
            <div className="quick-cats" role="group" aria-label="Categories">
              <button
                type="button"
                className={`quick-cat${category === "all" ? " is-active" : ""}`}
                aria-pressed={category === "all"}
                onClick={() => setCategory("all")}
              >
                All
              </button>
              {categoryChips.map((name) => (
                <button
                  key={name}
                  type="button"
                  className={`quick-cat${category === name ? " is-active" : ""}`}
                  aria-pressed={category === name}
                  onClick={() => setCategory(name)}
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
              <div className="menu-grid quick-grid">
                {shownMenu.map((item) => {
                  const unavailable = isUnavailable(item);
                  const inCart = qtyByItem.get(item.id) ?? 0;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`menu-tile${unavailable ? " is-unavailable" : ""}${inCart ? " is-in-cart" : ""}`}
                      disabled={busy || unavailable}
                      aria-label={`${item.name}, ${priceHint(item)}${inCart ? `, ${inCart} in bill` : ""}`}
                      onClick={() => tileClick(item)}
                      onPointerDown={(e) => {
                        if (e.button === 0) pressStart(item);
                      }}
                      onPointerUp={pressCancel}
                      onPointerLeave={pressCancel}
                      onPointerCancel={pressCancel}
                      onContextMenu={(e) => {
                        e.preventDefault();
                        pressCancel();
                        openSheet(item);
                      }}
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
            )}
            <p className="muted quick-menu__hint">Tap adds one · hold (or right-click) for size, options or a note.</p>
          </section>

          <section className="panel quick-cart" id="quick-cart" aria-labelledby="quick-cart-title">
            <div className="quick-cart__body">
              {lastSale ? <LastSaleStrip sale={lastSale} money={money} onDismiss={() => setLastSale(null)} /> : null}

              <div className="quick-cart__head">
                <h2 id="quick-cart-title">{empty ? "New bill" : `Bill · ${count} item${count === 1 ? "" : "s"}`}</h2>
                {!empty ? (
                  <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setClearAsk(true)}>
                    Clear
                  </button>
                ) : null}
              </div>

              {empty ? (
                <p className="muted quick-cart__empty">Tap items to start a bill.</p>
              ) : (
                <ul className="quick-lines">
                  {cart.map((line) => (
                    <li key={line.key} className="quick-line">
                      <div className="quick-line__main">
                        <span className="quick-line__name">{line.name}</span>
                        {line.modifier_names.length ? (
                          <span className="quick-line__sub">+ {line.modifier_names.join(" + ")}</span>
                        ) : null}
                        {line.kitchen_note ? <span className="quick-line__sub">“{line.kitchen_note}”</span> : null}
                      </div>
                      <div className="qty-row qty-row--ticket" role="group" aria-label={`${line.name} quantity`}>
                        <button
                          type="button"
                          className="qty-step"
                          disabled={busy}
                          aria-label={line.qty === 1 ? `Remove ${line.name}` : `One less ${line.name}`}
                          onClick={() => changeCart(setCartQty(cart, line.key, line.qty - 1))}
                        >
                          −
                        </button>
                        <span className="qty-value" aria-live="polite">
                          {line.qty}
                        </span>
                        <button
                          type="button"
                          className="qty-step"
                          disabled={busy}
                          aria-label={`One more ${line.name}`}
                          onClick={() => changeCart(setCartQty(cart, line.key, line.qty + 1))}
                        >
                          +
                        </button>
                      </div>
                      <strong className="quick-line__price">{money(multiplyMoney(line.unit_price, line.qty))}</strong>
                    </li>
                  ))}
                </ul>
              )}

              {settings?.packing_charge_enabled ? (
                <div className="pay-methods" role="group" aria-label="Order type">
                  <button
                    type="button"
                    className={`pay-chip${!parcel ? " is-active" : ""}`}
                    aria-pressed={!parcel}
                    disabled={busy}
                    onClick={() => changeParcel(false)}
                  >
                    EAT HERE
                  </button>
                  <button
                    type="button"
                    className={`pay-chip${parcel ? " is-active" : ""}`}
                    aria-pressed={parcel}
                    disabled={busy}
                    onClick={() => changeParcel(true)}
                  >
                    PARCEL
                  </button>
                </div>
              ) : null}

              {!empty ? (
                <dl className="quick-totals">
                  {moneyUnits(localTotals.packing) > 0 ? (
                    <div>
                      <dt>Packing</dt>
                      <dd>{money(localTotals.packing)}</dd>
                    </div>
                  ) : null}
                  {moneyUnits(localTotals.tax) > 0 && !serverTotal ? (
                    <div>
                      <dt>{settings?.prices_include_tax ? "GST (included)" : "GST"}</dt>
                      <dd>{money(localTotals.tax)}</dd>
                    </div>
                  ) : null}
                  <div className="quick-totals__grand">
                    <dt>Total</dt>
                    <dd>{totalText}</dd>
                  </div>
                </dl>
              ) : null}
            </div>

            <div className="quick-cart__foot">
              {!empty ? (
                <CashGiven total={total} value={given} disabled={busy} money={money} onChange={setGiven} />
              ) : null}

              <div className="quick-pay">
                <button
                  type="button"
                  className="btn btn-primary quick-pay__main"
                  disabled={busy || empty}
                  onClick={() => void sell("pay", "cash")}
                  aria-keyshortcuts="F8"
                >
                  {busy ? "Saving…" : `Cash ${empty ? "" : totalText}`}
                  <span className="kbd-hint" aria-hidden="true">F8</span>
                </button>
                <button
                  type="button"
                  className="btn btn-secondary quick-pay__main"
                  disabled={busy || empty}
                  onClick={() => void sell("pay", "upi")}
                  aria-keyshortcuts="F9"
                >
                  UPI {empty ? "" : totalText}
                  <span className="kbd-hint" aria-hidden="true">F9</span>
                </button>
              </div>
              <div className="quick-actions">
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy || empty}
                  onClick={() => void sell("pay", "card")}
                >
                  Card
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy || empty}
                  onClick={() => void sell("bill")}
                  aria-keyshortcuts="F4"
                  title="Print the bill now; take the payment from Unpaid bills later"
                >
                  Print bill · pay later <span className="kbd-hint" aria-hidden="true">F4</span>
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy || empty}
                  onClick={() => void sell("hold")}
                  title="Open as a normal ticket for discounts, buyer GSTIN or split payment"
                >
                  Open as ticket
                </button>
              </div>
            </div>
          </section>
        </div>
      </main>

      <div className="pos-dock" role="group" aria-label="Quick bill actions">
        <a className="btn btn-ghost pos-dock__summary" href="#quick-cart">
          <span>
            {count} item{count === 1 ? "" : "s"}
          </span>
          <small>{totalText}</small>
        </a>
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || empty}
          onClick={() => void sell("pay", "cash")}
        >
          Cash
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={busy || empty}
          onClick={() => void sell("pay", "upi")}
        >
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

      {settling ? (
        <SettleSheet
          bill={settling}
          busy={busy}
          error={settleError}
          money={money}
          onSettle={(m) => void settle(m)}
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
  money,
  onDismiss,
}: {
  sale: LastSale;
  money: (v: string | number | null | undefined, cur?: string) => string;
  onDismiss: () => void;
}) {
  const token = tokenText(sale.order);
  const amount = money(sale.total, sale.currency);
  let headline: string;
  if (sale.offline) {
    headline =
      sale.action === "bill"
        ? `Saved offline · ${amount} — the bill prints when back online`
        : `Saved offline · ${amount} ${sale.method ? METHOD_LABEL[sale.method] : ""} — bill number and print after sync`;
  } else if (sale.action === "bill") {
    headline = `Bill printed · ${amount} — waiting for payment`;
  } else {
    const who = sale.settledTitle ? `${sale.settledTitle} paid` : "Paid";
    headline = `${who} · ${amount} ${sale.method ? METHOD_LABEL[sale.method] : ""}`;
  }
  return (
    <div className={`quick-last${sale.offline ? " is-offline" : ""}`} role="status">
      <div className="quick-last__text">
        <strong>{headline}</strong>
        <span>
          {[sale.invoice && !sale.offline && sale.action === "pay" ? sale.invoice.number : null, token]
            .filter(Boolean)
            .join(" · ")}
        </span>
        {sale.change ? (
          <span className="quick-last__change">
            Return <strong>{money(sale.change, sale.currency)}</strong>
          </span>
        ) : null}
      </div>
      <div className="quick-last__actions">
        {sale.invoice && !sale.offline ? (
          <Link className="btn btn-ghost" href={`/pos/receipt/${sale.invoice.id}`}>
            {sale.action === "bill" ? "Show bill" : "Print"}
          </Link>
        ) : null}
        <button type="button" className="btn btn-ghost" onClick={onDismiss} aria-label="Hide last bill">
          ✕
        </button>
      </div>
    </div>
  );
}

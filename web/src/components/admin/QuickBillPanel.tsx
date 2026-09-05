"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  CashTenderPanel,
  cashTenderBlocksClose,
  parseCashTendered,
} from "@/components/admin/CashTenderPanel";
import { PortionPicker } from "@/components/admin/PortionPicker";
import { AppDialog } from "@/components/ui/AppDialog";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import {
  cartLineKey,
  hasVariablePortions,
  lineDisplayName,
  type Portion,
} from "@/lib/portions";
import { computeBillTax } from "@/lib/tax";
import { resolveDiscount, type DiscountMode } from "@/lib/discount";
import { useHoldRepeat } from "@/lib/useHoldRepeat";
import { BillDiscountField } from "@/components/admin/BillDiscountField";
import "@/styles/order-composer.css";
import "@/styles/admin-billing.css";

type MenuItem = {
  id: string;
  name: string;
  price: number;
  price_half?: number | null;
  price_three_quarter?: number | null;
  price_quarter?: number | null;
  available: boolean;
  is_veg: boolean;
  category_id: string;
  category_name: string;
  category_active: boolean;
};

type FloorTable = {
  id: string;
  name: string;
  status: string;
  area_name?: string | null;
};

type CartLine = {
  menuItemId: string;
  portion: Portion;
  name: string;
  unitPrice: number;
  qty: number;
};

type Settings = {
  tax_percent: number;
  tax_inclusive?: boolean;
  cgst_percent?: number;
  sgst_percent?: number;
  discount_pin_percent?: number;
};

type Props = {
  open: boolean;
  onClose: () => void;
  onDone: (tableId: string) => void;
};

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

function HoldAddButton({
  item,
  qty,
  onAdd,
}: {
  item: MenuItem;
  qty: number;
  onAdd: (i: MenuItem) => void;
}) {
  const multi = hasVariablePortions(item);
  const hold = useHoldRepeat(() => onAdd(item));
  const handlers = multi
    ? { onClick: () => onAdd(item) }
    : hold;
  return (
    <button
      type="button"
      className={`order-menu-item${qty > 0 ? " is-in-cart" : ""}${multi ? " has-portions" : ""}`}
      {...handlers}
      title={multi ? "Tap to choose plate size" : "Tap or hold to add"}
    >
      {qty > 0 ? <span className="order-menu-qty-badge">{qty}</span> : null}
      <span className="order-menu-item-name">
        <span className="order-menu-item-title">{item.name}</span>
        <span className={`order-diet-tag${item.is_veg ? " is-veg" : " is-nonveg"}`}>
          {item.is_veg ? "Veg" : "Non-veg"}
        </span>
      </span>
      <span className="order-menu-item-foot">
        <span className="order-menu-item-price">{formatMoney(item.price)}</span>
        <span className="material-symbols-outlined">add_circle</span>
      </span>
    </button>
  );
}

/**
 * Manager walk-in / counter bill: pick items, optional table, collect payment now.
 */
export function QuickBillPanel({ open, onClose, onDone }: Props) {
  const [tables, setTables] = useState<FloorTable[]>([]);
  const [menuItems, setMenuItems] = useState<MenuItem[]>([]);
  const [tableId, setTableId] = useState(""); // "" = Counter / walk-in
  const [cart, setCart] = useState<CartLine[]>([]);
  const [menuQuery, setMenuQuery] = useState("");
  const [settings, setSettings] = useState<Settings>({ tax_percent: 5 });
  const [method, setMethod] = useState("CASH");
  const [cashGiven, setCashGiven] = useState("");
  const [discountMode, setDiscountMode] = useState<DiscountMode>("percent");
  const [discountInput, setDiscountInput] = useState("");
  const [managerPin, setManagerPin] = useState("");
  const [pinError, setPinError] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [booting, setBooting] = useState(false);
  const [portionItem, setPortionItem] = useState<MenuItem | null>(null);
  const [successInfo, setSuccessInfo] = useState<{
    amount: number;
    method: string;
    itemCount: number;
    tableId: string;
  } | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    (async () => {
      setBooting(true);
      setError("");
      setCart([]);
      setTableId("");
      setCashGiven("");
      setDiscountInput("");
      setDiscountMode("percent");
      setManagerPin("");
      setPinError("");
      setMethod("CASH");
      try {
        const [t, m, s] = await Promise.all([
          apiFetch<Paginated<FloorTable> | FloorTable[]>("/tables/"),
          apiFetch<Paginated<MenuItem> | MenuItem[]>("/menu-items/"),
          apiFetch<Settings>("/settings").catch((): Settings => ({ tax_percent: 5 })),
        ]);
        if (cancelled) return;
        setTables(
          unwrapList(t).filter(
            (x) => x.name.toLowerCase() !== "counter" && x.status === "FREE",
          ),
        );
        setMenuItems(unwrapList(m));
        setSettings(s);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not open quick bill");
      } finally {
        if (!cancelled) setBooting(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open]);

  useEffect(() => {
    if (!open || booting) return;
    const id = window.setTimeout(() => searchRef.current?.focus(), 80);
    return () => window.clearTimeout(id);
  }, [open, booting]);

  const visibleMenu = useMemo(
    () => menuItems.filter((i) => i.available && i.category_active),
    [menuItems],
  );

  const filteredMenu = useMemo(() => {
    const q = menuQuery.trim().toLowerCase();
    if (!q) return visibleMenu;
    return visibleMenu.filter(
      (i) =>
        i.name.toLowerCase().includes(q) || i.category_name.toLowerCase().includes(q),
    );
  }, [visibleMenu, menuQuery]);

  const sections = useMemo(() => {
    const map = new Map<string, MenuItem[]>();
    for (const item of filteredMenu) {
      const key = item.category_name || "Other";
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(item);
    }
    return [...map.entries()].map(([title, items]) => ({ title, items }));
  }, [filteredMenu]);

  const subtotal = cart.reduce((s, l) => s + l.unitPrice * l.qty, 0);
  const { discount, discountPct } = resolveDiscount(discountInput, discountMode, subtotal);
  const discountPinPercent = settings.discount_pin_percent ?? 10;
  const needsManagerPin =
    discount > 0 && discountPinPercent > 0 && discountPct >= discountPinPercent;
  const taxPct = settings.tax_percent ?? 5;
  const { tax, due, cgst, sgst, taxableValue } = computeBillTax(
    subtotal,
    discount,
    taxPct,
    Boolean(settings.tax_inclusive),
    {
      cgstPercent: settings.cgst_percent ?? taxPct / 2,
      sgstPercent: settings.sgst_percent ?? taxPct / 2,
    },
  );
  const cartCount = cart.reduce((s, l) => s + l.qty, 0);
  const blockPay =
    cart.length === 0 || (method === "CASH" && cashTenderBlocksClose(due, cashGiven));

  function addPortion(item: MenuItem, portion: Portion, unitPrice: number) {
    setError("");
    const safePortion = portion || "FULL";
    const name = lineDisplayName(item.name, safePortion);
    setCart((prev) => {
      const key = cartLineKey(item.id, safePortion);
      const existing = prev.find(
        (l) => cartLineKey(l.menuItemId, l.portion || "FULL") === key,
      );
      if (existing) {
        return prev.map((l) =>
          cartLineKey(l.menuItemId, l.portion || "FULL") === key
            ? { ...l, qty: l.qty + 1 }
            : l,
        );
      }
      return [
        ...prev,
        {
          menuItemId: item.id,
          portion: safePortion,
          name,
          unitPrice,
          qty: 1,
        },
      ];
    });
  }

  function addItem(item: MenuItem) {
    if (hasVariablePortions(item)) {
      setPortionItem(item);
      return;
    }
    addPortion(item, "FULL", item.price);
  }

  function setQty(menuItemId: string, portion: Portion, qty: number) {
    const key = cartLineKey(menuItemId, portion);
    setCart((prev) => {
      if (qty <= 0) return prev.filter((l) => cartLineKey(l.menuItemId, l.portion) !== key);
      return prev.map((l) =>
        cartLineKey(l.menuItemId, l.portion) === key ? { ...l, qty } : l,
      );
    });
  }

  async function billNow(e: FormEvent) {
    e.preventDefault();
    if (blockPay || busy) return;
    if (needsManagerPin && managerPin.trim().length !== 4) {
      setPinError(`Enter 4-digit manager PIN (discount ≥ ${discountPinPercent}%).`);
      setError("");
      return;
    }
    setBusy(true);
    setError("");
    setPinError("");
    try {
      const created = await apiFetch<{ id: string; table_id: string }>("/orders/", {
        method: "POST",
        body: JSON.stringify({
          ...(tableId ? { table_id: tableId } : {}),
          bill_now: true,
          items: cart.map((line) => ({
            menu_item_id: line.menuItemId,
            name: line.name,
            unit_price: line.unitPrice,
            qty: line.qty,
            portion: line.portion,
          })),
        }),
      });

      const body: {
        table_id: string;
        method: string;
        discount_amount?: number;
        amount_tendered?: number;
        manager_pin?: string;
      } = {
        table_id: created.table_id,
        method,
      };
      if (discount > 0) body.discount_amount = discount;
      if (needsManagerPin) body.manager_pin = managerPin.trim();
      if (method === "CASH") {
        const tendered = parseCashTendered(cashGiven);
        if (tendered != null) body.amount_tendered = tendered;
      }

      await apiFetch("/billing/close", {
        method: "POST",
        body: JSON.stringify(body),
      });

      setSuccessInfo({
        amount: due,
        method,
        itemCount: cartCount,
        tableId: created.table_id,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not complete bill";
      if (/pin/i.test(msg)) {
        setPinError(msg);
        setError("");
      } else {
        setPinError("");
        setError(msg);
      }
    } finally {
      setBusy(false);
    }
  }

  function finishSuccess() {
    const tableIdDone = successInfo?.tableId || "";
    setSuccessInfo(null);
    onDone(tableIdDone);
  }

  if (!open) return null;

  if (successInfo) {
    const methodLabel =
      successInfo.method === "CASH"
        ? "Cash"
        : successInfo.method === "UPI"
          ? "UPI"
          : successInfo.method === "CARD"
            ? "Card"
            : "Other";
    return (
      <AppDialog
        open
        variant="success"
        title="Bill paid"
        message={`${formatMoney(successInfo.amount)} · ${methodLabel} · ${successInfo.itemCount} item${
          successInfo.itemCount === 1 ? "" : "s"
        }`}
        primaryLabel="Done"
        onClose={finishSuccess}
        onPrimary={finishSuccess}
      />
    );
  }

  return (
    <div className="bill-add-items-overlay quick-bill-overlay" role="dialog" aria-modal="true">
      <form className="order-composer panel quick-bill-panel" onSubmit={billNow}>
        <div className="panel-toolbar order-composer-head">
          <div>
            <strong className="section-title">Quick bill</strong>
            <p className="meta-line">
              Walk-in / counter — table optional · pick items · collect payment
            </p>
          </div>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Cancel
          </button>
        </div>

        {error ? <p className="order-composer-error">{error}</p> : null}
        {booting ? <p className="meta-line" style={{ padding: "0 18px" }}>Loading menu…</p> : null}

        <div className="quick-bill-body">
          <div className="quick-bill-menu">
            <div className="order-composer-menu-toolbar">
              <div className="field order-composer-search">
                <label htmlFor="quick-bill-table">Table (optional)</label>
                <select
                  id="quick-bill-table"
                  value={tableId}
                  onChange={(e) => setTableId(e.target.value)}
                  disabled={busy}
                >
                  <option value="">Walk-in / Counter</option>
                  {tables.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                      {t.area_name ? ` · ${t.area_name}` : ""}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field order-composer-search">
                <label htmlFor="quick-bill-search">Search menu</label>
                <input
                  id="quick-bill-search"
                  ref={searchRef}
                  type="search"
                  placeholder="Type to find item…"
                  value={menuQuery}
                  onChange={(e) => setMenuQuery(e.target.value)}
                  autoComplete="off"
                  disabled={busy}
                />
              </div>
            </div>

            <div className="order-composer-menu-scroll">
              {sections.length === 0 ? (
                <p className="empty-hint">No menu items available.</p>
              ) : (
                sections.map((section) => (
                  <div key={section.title} className="order-menu-section">
                    <h3 className="order-menu-section-title">{section.title}</h3>
                    <ul className="order-menu-list">
                      {section.items.map((item) => (
                        <li key={item.id}>
                          <HoldAddButton
                            item={item}
                            qty={cart
                              .filter((l) => l.menuItemId === item.id)
                              .reduce((s, l) => s + l.qty, 0)}
                            onAdd={addItem}
                          />
                        </li>
                      ))}
                    </ul>
                  </div>
                ))
              )}
            </div>
          </div>

          <aside className="quick-bill-side">
            <div className="quick-bill-cart-block">
              <div className="order-composer-cart-head">
                <strong>Added · {cartCount}</strong>
                <span>{tableId ? tables.find((t) => t.id === tableId)?.name : "Counter"}</span>
              </div>

              {cart.length === 0 ? (
                <p className="empty-hint">Tap menu cards to add items here.</p>
              ) : (
                <ul className="quick-bill-cart-list">
                  {cart.map((line) => (
                    <li
                      key={`${line.menuItemId}:${line.portion || "FULL"}:${line.unitPrice}`}
                      className="quick-bill-cart-row"
                    >
                      <div className="quick-bill-cart-info">
                        <strong>{line.name}</strong>
                        <span>
                          {formatMoney(line.unitPrice)} × {line.qty} ={" "}
                          {formatMoney(line.unitPrice * line.qty)}
                        </span>
                      </div>
                      <div className="quick-bill-cart-qty" role="group" aria-label={`Qty ${line.name}`}>
                        <button
                          type="button"
                          className="quick-bill-qty-btn"
                          aria-label="Decrease"
                          onClick={() => setQty(line.menuItemId, line.portion, line.qty - 1)}
                        >
                          −
                        </button>
                        <span className="quick-bill-qty-val">{line.qty}</span>
                        <button
                          type="button"
                          className="quick-bill-qty-btn"
                          aria-label="Increase"
                          onClick={() => setQty(line.menuItemId, line.portion, line.qty + 1)}
                        >
                          +
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="bill-breakdown" style={{ marginTop: 10 }}>
              <BillDiscountField
                id="quick-discount"
                mode={discountMode}
                value={discountInput}
                disabled={busy || cart.length === 0}
                mirrorHint={
                  discount > 0
                    ? discountMode === "percent"
                      ? `= ${formatMoney(discount)}`
                      : `= ${discountPct.toFixed(discountPct % 1 ? 1 : 0)}%`
                    : undefined
                }
                onModeChange={(next) => {
                  setDiscountMode(next);
                  setDiscountInput("");
                  setManagerPin("");
                  setPinError("");
                }}
                onChange={(v) => {
                  setDiscountInput(v);
                  setManagerPin("");
                  setPinError("");
                }}
              />
              {needsManagerPin ? (
                <div className="bill-pin-field">
                  <div className="bill-discount-inline">
                    <label htmlFor="quick-mgr-pin">Manager PIN</label>
                    <input
                      id="quick-mgr-pin"
                      type="password"
                      inputMode="numeric"
                      maxLength={4}
                      placeholder="4 digits"
                      value={managerPin}
                      disabled={busy}
                      aria-invalid={Boolean(pinError)}
                      aria-describedby={pinError ? "quick-mgr-pin-error" : undefined}
                      onChange={(e) => {
                        setManagerPin(e.target.value.replace(/\D/g, "").slice(0, 4));
                        setPinError("");
                      }}
                      autoComplete="off"
                    />
                  </div>
                  {pinError ? (
                    <p id="quick-mgr-pin-error" className="bill-pin-error" role="alert">
                      {pinError}
                    </p>
                  ) : null}
                </div>
              ) : null}
              <div className="bill-total-row">
                <span>Taxable</span>
                <span className="mono">{formatMoney(taxableValue)}</span>
              </div>
              {tax > 0 ? (
                <>
                  <div className="bill-total-row">
                    <span>GST</span>
                    <span className="mono">{formatMoney(tax)}</span>
                  </div>
                  <div className="bill-total-row bill-tax-split">
                    <span>SGST / CGST</span>
                    <span className="mono">
                      {formatMoney(sgst)} / {formatMoney(cgst)}
                    </span>
                  </div>
                </>
              ) : null}
              <div className="bill-due-card" style={{ marginTop: 8 }}>
                <span className="bill-due-label">Net total</span>
                <strong className="bill-due-value mono">{formatMoney(due)}</strong>
              </div>
            </div>

            <div className="field" style={{ marginTop: 12 }}>
              <label>Payment</label>
              <div className="bill-pay-methods" role="group" aria-label="Payment method">
                {(
                  [
                    ["CASH", "Cash"],
                    ["UPI", "UPI"],
                    ["CARD", "Card"],
                    ["OTHER", "Other"],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    className={`bill-pay-chip${method === value ? " is-active" : ""}`}
                    disabled={busy}
                    onClick={() => {
                      setMethod(value);
                      setCashGiven("");
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {method === "CASH" ? (
              <CashTenderPanel
                billTotal={due}
                cashGiven={cashGiven}
                onCashGivenChange={setCashGiven}
                disabled={busy || cart.length === 0}
              />
            ) : null}

            <button
              type="submit"
              className="btn btn-primary bill-mark-paid"
              style={{ marginTop: 14 }}
              disabled={busy || blockPay}
            >
              {busy ? "Billing…" : `Bill now · ${formatMoney(due)}`}
            </button>
          </aside>
        </div>
      </form>
      {portionItem ? (
        <PortionPicker
          item={portionItem}
          open
          onClose={() => setPortionItem(null)}
          onPick={(portion, price) => addPortion(portionItem, portion, price)}
        />
      ) : null}
    </div>
  );
}

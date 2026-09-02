"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import {
  FloorDesigner,
  type FloorArea,
  type FloorTable,
  type RestaurantFloor,
} from "@/components/admin/FloorDesigner";
import {
  canSelectTableForOrder,
  orderTableIdForSelection,
  selectionIdsForTable,
  selectionLabel,
} from "@/components/admin/TableGroupsManager";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import { OrderSentPanel } from "@/components/ui/OrderSentPanel";
import "@/styles/order-composer.css";

type MenuItem = {
  id: string;
  name: string;
  price: number;
  available: boolean;
  is_veg: boolean;
  category_id: string;
  category_name: string;
  category_active: boolean;
};

type CartLine = {
  menuItemId: string;
  name: string;
  unitPrice: number;
  qty: number;
};

type Step = "table" | "menu";
type DietFilter = "all" | "veg" | "nonveg";

type Props = {
  open: boolean;
  onClose: () => void;
  onCreated?: () => void;
  /** Skip table pick and open menu for this table. */
  initialTableId?: string | null;
};

export function OrderComposer({ open, onClose, onCreated, initialTableId = null }: Props) {
  const [step, setStep] = useState<Step>("table");
  const [floors, setFloors] = useState<RestaurantFloor[]>([]);
  const [selectedFloorId, setSelectedFloorId] = useState("");
  const [areas, setAreas] = useState<FloorArea[]>([]);
  const [tables, setTables] = useState<FloorTable[]>([]);
  const [menuItems, setMenuItems] = useState<MenuItem[]>([]);
  const [selectedTableId, setSelectedTableId] = useState("");
  const [cart, setCart] = useState<CartLine[]>([]);
  const [note, setNote] = useState("");
  const [menuQuery, setMenuQuery] = useState("");
  const [dietFilter, setDietFilter] = useState<DietFilter>("all");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [rotated, setRotated] = useState(false);
  const [sent, setSent] = useState<{
    id: string;
    tableName: string;
    placedAt?: string | null;
    itemCount: number;
  } | null>(null);

  async function loadFloorData() {
    const [f, a, t, m] = await Promise.all([
      apiFetch<Paginated<RestaurantFloor> | RestaurantFloor[]>("/floors/"),
      apiFetch<Paginated<FloorArea> | FloorArea[]>("/floor-areas/"),
      apiFetch<Paginated<FloorTable> | FloorTable[]>("/tables/"),
      apiFetch<Paginated<MenuItem> | MenuItem[]>("/menu-items/"),
    ]);
    const floorList = unwrapList(f);
    const tableList = unwrapList(t);
    setFloors(floorList);
    setAreas(unwrapList(a));
    setTables(tableList);
    setMenuItems(unwrapList(m));
    setSelectedFloorId((prev) => {
      if (prev && floorList.some((fl) => fl.id === prev)) return prev;
      const fromInitial = initialTableId
        ? tableList.find((tb) => tb.id === initialTableId)?.floor_id
        : "";
      if (fromInitial && floorList.some((fl) => fl.id === fromInitial)) return fromInitial;
      return floorList[0]?.id || "";
    });
    return tableList;
  }

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    (async () => {
      const tableList = await loadFloorData();
      if (cancelled) return;
      if (initialTableId && tableList.some((tb) => tb.id === initialTableId)) {
        setSelectedTableId(initialTableId);
        setStep("menu");
        setCart([]);
        setNote("");
        setError("");
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialTableId]);

  function resetComposer() {
    setStep("table");
    setSelectedTableId("");
    setCart([]);
    setNote("");
    setMenuQuery("");
    setDietFilter("all");
    setCategoryFilter("all");
    setError("");
    setSent(null);
  }

  function handleClose() {
    resetComposer();
    onClose();
  }

  const selectedFloor = floors.find((f) => f.id === selectedFloorId);
  const floorAreas = areas.filter((a) => a.floor_id === selectedFloorId);
  const floorTables = tables.filter((t) => t.floor_id === selectedFloorId);
  const selectedTable = floorTables.find((t) => t.id === selectedTableId);
  const highlightedTableIds = useMemo(
    () => selectionIdsForTable(selectedTable, selectedTableId),
    [selectedTable, selectedTableId],
  );
  const orderTableId = orderTableIdForSelection(selectedTable);

  const visibleMenu = useMemo(
    () => menuItems.filter((item) => item.available && item.category_active),
    [menuItems],
  );

  const categories = useMemo(() => {
    const map = new Map<string, string>();
    for (const item of visibleMenu) {
      map.set(item.category_id, item.category_name);
    }
    return [...map.entries()]
      .map(([id, name]) => ({ id, name }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [visibleMenu]);

  const filteredMenu = useMemo(() => {
    let items = visibleMenu;
    if (dietFilter === "veg") items = items.filter((item) => item.is_veg);
    if (dietFilter === "nonveg") items = items.filter((item) => !item.is_veg);
    if (categoryFilter !== "all") {
      items = items.filter((item) => item.category_id === categoryFilter);
    }
    const q = menuQuery.trim().toLowerCase();
    if (q) {
      items = items.filter(
        (item) =>
          item.name.toLowerCase().includes(q) ||
          item.category_name.toLowerCase().includes(q),
      );
    }
    return items;
  }, [visibleMenu, dietFilter, categoryFilter, menuQuery]);

  const menuSections = useMemo(() => {
    const map = new Map<string, MenuItem[]>();
    for (const item of filteredMenu) {
      const key = item.category_name || "Other";
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(item);
    }
    return [...map.entries()].map(([title, items]) => ({ title, items }));
  }, [filteredMenu]);

  const cartTotal = cart.reduce((sum, line) => sum + line.unitPrice * line.qty, 0);
  const cartCount = cart.reduce((sum, line) => sum + line.qty, 0);

  function addItem(item: MenuItem) {
    setError("");
    setCart((prev) => {
      const existing = prev.find((l) => l.menuItemId === item.id);
      if (existing) {
        return prev.map((l) =>
          l.menuItemId === item.id ? { ...l, qty: l.qty + 1 } : l,
        );
      }
      return [
        ...prev,
        { menuItemId: item.id, name: item.name, unitPrice: item.price, qty: 1 },
      ];
    });
  }

  function setQty(menuItemId: string, qty: number) {
    setCart((prev) => {
      if (qty <= 0) return prev.filter((l) => l.menuItemId !== menuItemId);
      return prev.map((l) => (l.menuItemId === menuItemId ? { ...l, qty } : l));
    });
  }

  async function submitOrder(e: FormEvent) {
    e.preventDefault();
    if (!orderTableId || cart.length === 0) return;
    setSubmitting(true);
    setError("");
    const itemCount = cart.reduce((s, l) => s + l.qty, 0);
    const tableLabel = selectionLabel(selectedTable) || "Table";
    try {
      const created = await apiFetch<{
        id: string;
        table_name?: string;
        placed_at?: string;
        items?: { qty: number }[];
      }>("/orders/", {
        method: "POST",
        body: JSON.stringify({
          table_id: orderTableId,
          note: note.trim(),
          items: cart.map((line) => ({
            menu_item_id: line.menuItemId,
            name: line.name,
            unit_price: line.unitPrice,
            qty: line.qty,
          })),
        }),
      });
      await loadFloorData();
      onCreated?.();
      setCart([]);
      setNote("");
      setSent({
        id: created.id,
        tableName: created.table_name || tableLabel,
        placedAt: created.placed_at,
        itemCount: (created.items || []).reduce((s, i) => s + (i.qty || 0), 0) || itemCount,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not place order");
    } finally {
      setSubmitting(false);
    }
  }

  if (!open) return null;

  if (sent) {
    return (
      <OrderSentPanel
        open
        order={sent}
        onBack={() => {
          setSent(null);
          handleClose();
        }}
        onAddMore={() => {
          setSent(null);
          setStep("menu");
          setCart([]);
          setNote("");
          setError("");
        }}
      />
    );
  }

  return (
    <section className="order-composer panel">
      <div className="panel-toolbar order-composer-head">
        <div>
          <strong className="section-title">New order</strong>
          <p className="meta-line">
            {step === "table"
              ? "Step 1 — choose a table"
              : `Step 2 — add items for ${selectionLabel(selectedTable) || "table"}`}
          </p>
        </div>
        <div className="order-composer-head-actions">
          {step === "table" ? (
            <button type="button" className="btn btn-ghost" onClick={() => setRotated((r) => !r)}>
              {rotated ? "Normal view" : "Rotate view"}
            </button>
          ) : null}
          <button type="button" className="btn btn-ghost" onClick={handleClose}>
            Cancel
          </button>
        </div>
      </div>

      <div className="order-composer-steps" aria-label="Order steps">
        <span className={`order-step${step === "table" ? " is-active" : " is-done"}`}>1. Table</span>
        <span className="order-step-sep" />
        <span className={`order-step${step === "menu" ? " is-active" : ""}`}>2. Menu</span>
      </div>

      {error ? <p className="order-composer-error">{error}</p> : null}

      {step === "table" ? (
        <div className="order-composer-step order-composer-step-table">
          {floors.length > 1 ? (
            <div className="fp-floor-tabs order-composer-tabs">
              {floors.map((floor) => (
                <button
                  key={floor.id}
                  type="button"
                  className={`fp-floor-tab${selectedFloorId === floor.id ? " is-active" : ""}`}
                  onClick={() => setSelectedFloorId(floor.id)}
                >
                  {floor.name}
                </button>
              ))}
            </div>
          ) : null}

          <div className="order-composer-floor-label">
            {selectedTable ? (
              <>
                Selected: <strong>{selectionLabel(selectedTable)}</strong>
                {selectedTable.area_name ? ` · ${selectedTable.area_name}` : ""}
                <span className={`badge badge-${selectedTable.status === "FREE" ? "ok" : "warn"}`}>
                  {selectedTable.status}
                </span>
              </>
            ) : (
              "Tap a table on the floor plan"
            )}
          </div>

          <FloorDesigner
            areas={floorAreas}
            tables={floorTables}
            mode="select"
            floor={selectedFloor}
            rotated={rotated}
            selectedTableId={selectedTableId}
            selectedTableIds={highlightedTableIds}
            canSelectTable={canSelectTableForOrder}
            onTableClick={(table) => {
              setSelectedTableId(table.id);
              setError("");
            }}
          />

          <div className="order-composer-step-foot">
            <button
              type="button"
              className="btn btn-primary"
              disabled={!selectedTableId}
              onClick={() => setStep("menu")}
            >
              Continue to menu
            </button>
          </div>
        </div>
      ) : (
        <form className="order-composer-step order-composer-step-menu" onSubmit={submitOrder}>
          <div className="order-composer-menu-toolbar">
            <div className="field order-composer-search">
              <label htmlFor="order-menu-search">Search</label>
              <input
                id="order-menu-search"
                type="search"
                placeholder="Item name…"
                value={menuQuery}
                onChange={(e) => setMenuQuery(e.target.value)}
              />
            </div>

            <div className="order-filter-group">
              <span className="order-filter-label">Type</span>
              <div className="order-filter-chips">
                {(
                  [
                    { id: "all", label: "All" },
                    { id: "veg", label: "Veg" },
                    { id: "nonveg", label: "Non-veg" },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    className={`chip${dietFilter === opt.id ? " is-active" : ""}`}
                    onClick={() => setDietFilter(opt.id)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="order-filter-group">
              <span className="order-filter-label">Category</span>
              <div className="order-filter-chips">
                <button
                  type="button"
                  className={`chip${categoryFilter === "all" ? " is-active" : ""}`}
                  onClick={() => setCategoryFilter("all")}
                >
                  All
                </button>
                {categories.map((cat) => (
                  <button
                    key={cat.id}
                    type="button"
                    className={`chip${categoryFilter === cat.id ? " is-active" : ""}`}
                    onClick={() => setCategoryFilter(cat.id)}
                  >
                    {cat.name}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="order-composer-menu-scroll">
            {menuSections.length === 0 ? (
              <p className="empty-hint">No items match these filters.</p>
            ) : (
              menuSections.map((section) => (
                <div key={section.title} className="order-menu-section">
                  <h3 className="order-menu-section-title">{section.title}</h3>
                  <ul className="order-menu-list">
                    {section.items.map((item) => (
                      <li key={item.id}>
                        <button type="button" className="order-menu-item" onClick={() => addItem(item)}>
                          <span className="order-menu-item-name">
                            {item.name}
                            <span className={`order-diet-tag${item.is_veg ? " is-veg" : " is-nonveg"}`}>
                              {item.is_veg ? "Veg" : "Non-veg"}
                            </span>
                          </span>
                          <span className="order-menu-item-price">₹{item.price}</span>
                          <span className="material-symbols-outlined">add_circle</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ))
            )}
          </div>

          <div className="order-composer-cart">
            <div className="order-composer-cart-head">
              <strong>Cart · {selectedTable?.name}</strong>
              <span>{cartCount} item{cartCount === 1 ? "" : "s"}</span>
            </div>
            {cart.length === 0 ? (
              <p className="empty-hint">Tap menu items to add them.</p>
            ) : (
              <ul className="order-cart-lines">
                {cart.map((line) => (
                  <li key={line.menuItemId}>
                    <div className="order-cart-line-info">
                      <strong>{line.name}</strong>
                      <span>₹{line.unitPrice} each</span>
                    </div>
                    <div className="order-cart-qty">
                      <button type="button" className="icon-btn" onClick={() => setQty(line.menuItemId, line.qty - 1)} aria-label="Decrease">
                        <span className="material-symbols-outlined">remove</span>
                      </button>
                      <span>{line.qty}</span>
                      <button type="button" className="icon-btn" onClick={() => setQty(line.menuItemId, line.qty + 1)} aria-label="Increase">
                        <span className="material-symbols-outlined">add</span>
                      </button>
                    </div>
                    <span className="order-cart-line-total">₹{line.unitPrice * line.qty}</span>
                  </li>
                ))}
              </ul>
            )}

            <div className="field">
              <label htmlFor="order-note">Kitchen note (optional)</label>
              <input
                id="order-note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="e.g. less spicy, no onion"
              />
            </div>

            <div className="order-composer-foot">
              <div className="order-composer-total">
                <span>Total</span>
                <strong>₹{cartTotal.toLocaleString("en-IN")}</strong>
              </div>
              <button type="submit" className="btn btn-primary" disabled={submitting || cart.length === 0}>
                {submitting ? "Sending…" : "Send to kitchen"}
              </button>
            </div>
          </div>
        </form>
      )}
    </section>
  );
}

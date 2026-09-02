"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import {
  FloorDesigner,
  type FloorArea,
  type FloorTable,
  type RestaurantFloor,
} from "@/components/admin/FloorDesigner";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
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

type Props = {
  onCreated?: () => void;
};

export function OrderComposer({ onCreated }: Props) {
  const [floors, setFloors] = useState<RestaurantFloor[]>([]);
  const [selectedFloorId, setSelectedFloorId] = useState("");
  const [areas, setAreas] = useState<FloorArea[]>([]);
  const [tables, setTables] = useState<FloorTable[]>([]);
  const [menuItems, setMenuItems] = useState<MenuItem[]>([]);
  const [selectedTableId, setSelectedTableId] = useState("");
  const [cart, setCart] = useState<CartLine[]>([]);
  const [note, setNote] = useState("");
  const [menuQuery, setMenuQuery] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [rotated, setRotated] = useState(false);

  async function loadFloorData() {
    const [f, a, t, m] = await Promise.all([
      apiFetch<Paginated<RestaurantFloor> | RestaurantFloor[]>("/floors/"),
      apiFetch<Paginated<FloorArea> | FloorArea[]>("/floor-areas/"),
      apiFetch<Paginated<FloorTable> | FloorTable[]>("/tables/"),
      apiFetch<Paginated<MenuItem> | MenuItem[]>("/menu-items/"),
    ]);
    const floorList = unwrapList(f);
    setFloors(floorList);
    setAreas(unwrapList(a));
    setTables(unwrapList(t));
    setMenuItems(unwrapList(m));
    setSelectedFloorId((prev) => {
      if (prev && floorList.some((fl) => fl.id === prev)) return prev;
      return floorList[0]?.id || "";
    });
  }

  useEffect(() => {
    loadFloorData();
  }, []);

  const selectedFloor = floors.find((f) => f.id === selectedFloorId);
  const floorAreas = areas.filter((a) => a.floor_id === selectedFloorId);
  const floorTables = tables.filter((t) => t.floor_id === selectedFloorId);
  const selectedTable = floorTables.find((t) => t.id === selectedTableId);

  const visibleMenu = useMemo(
    () =>
      menuItems.filter(
        (item) => item.available && item.category_active,
      ),
    [menuItems],
  );

  const filteredMenu = useMemo(() => {
    const q = menuQuery.trim().toLowerCase();
    if (!q) return visibleMenu;
    return visibleMenu.filter(
      (item) =>
        item.name.toLowerCase().includes(q) ||
        item.category_name.toLowerCase().includes(q),
    );
  }, [visibleMenu, menuQuery]);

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
    if (!selectedTableId) {
      setError("Choose a table on the floor plan first.");
      return;
    }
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

  function clearComposer() {
    setCart([]);
    setNote("");
    setError("");
    setSuccess("");
  }

  async function submitOrder(e: FormEvent) {
    e.preventDefault();
    if (!selectedTableId || cart.length === 0) return;
    setSubmitting(true);
    setError("");
    setSuccess("");
    try {
      await apiFetch("/orders/", {
        method: "POST",
        body: JSON.stringify({
          table_id: selectedTableId,
          note: note.trim(),
          items: cart.map((line) => ({
            menu_item_id: line.menuItemId,
            name: line.name,
            unit_price: line.unitPrice,
            qty: line.qty,
          })),
        }),
      });
      setSuccess(`Order sent for ${selectedTable?.name ?? "table"}.`);
      clearComposer();
      setSelectedTableId("");
      await loadFloorData();
      onCreated?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not place order");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="order-composer panel">
      <div className="panel-toolbar order-composer-head">
        <div>
          <strong className="section-title">New order</strong>
          <p className="meta-line">Pick a table, add menu items, then send to kitchen.</p>
        </div>
        <button type="button" className="btn btn-ghost" onClick={() => setRotated((r) => !r)}>
          {rotated ? "Normal view" : "Rotate view"}
        </button>
      </div>

      {success ? <p className="banner-ok">{success}</p> : null}
      {error ? <p className="order-composer-error">{error}</p> : null}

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

      <div className="order-composer-grid">
        <div className="order-composer-floor">
          <div className="order-composer-floor-label">
            {selectedTable ? (
              <>
                Table <strong>{selectedTable.name}</strong>
                {selectedTable.area_name ? ` · ${selectedTable.area_name}` : ""}
                <span className={`badge badge-${selectedTable.status === "FREE" ? "ok" : "warn"}`}>
                  {selectedTable.status}
                </span>
              </>
            ) : (
              "Tap a table to start"
            )}
          </div>
          <FloorDesigner
            areas={floorAreas}
            tables={floorTables}
            mode="select"
            floor={selectedFloor}
            rotated={rotated}
            selectedTableId={selectedTableId}
            onTableClick={(table) => {
              setSelectedTableId(table.id);
              setError("");
            }}
          />
        </div>

        <form className="order-composer-menu" onSubmit={submitOrder}>
          <div className="field order-composer-search">
            <label htmlFor="order-menu-search">Search menu</label>
            <input
              id="order-menu-search"
              type="search"
              placeholder="Item or category…"
              value={menuQuery}
              onChange={(e) => setMenuQuery(e.target.value)}
            />
          </div>

          <div className="order-composer-menu-scroll">
            {menuSections.length === 0 ? (
              <p className="empty-hint">No available menu items. Add items on the Menu page.</p>
            ) : (
              menuSections.map((section) => (
                <div key={section.title} className="order-menu-section">
                  <h3 className="order-menu-section-title">{section.title}</h3>
                  <ul className="order-menu-list">
                    {section.items.map((item) => (
                      <li key={item.id}>
                        <button
                          type="button"
                          className="order-menu-item"
                          onClick={() => addItem(item)}
                          disabled={!selectedTableId}
                        >
                          <span className="order-menu-item-name">
                            {item.name}
                            <span className="order-menu-item-meta">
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
              <strong>Cart</strong>
              <span>{cartCount} item{cartCount === 1 ? "" : "s"}</span>
            </div>
            {cart.length === 0 ? (
              <p className="empty-hint">Add items from the menu.</p>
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
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting || !selectedTableId || cart.length === 0}
              >
                {submitting ? "Sending…" : "Send to kitchen"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </section>
  );
}

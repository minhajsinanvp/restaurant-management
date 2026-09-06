"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminShell } from "@/components/AdminShell";
import { api, ApiError } from "@/lib/api";
import type { MenuItem, RecipeComponent, StockItem } from "@/lib/types";
import { useAdminSession } from "@/lib/useAdminSession";

const UNITS = ["pcs", "kg", "g", "L", "ml"];

export default function InventoryPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [items, setItems] = useState<StockItem[]>([]);
  const [low, setLow] = useState<StockItem[]>([]);
  const [menu, setMenu] = useState<MenuItem[]>([]);
  const [recipes, setRecipes] = useState<RecipeComponent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [name, setName] = useState("");
  const [unit, setUnit] = useState("pcs");
  const [qty, setQty] = useState("0");
  const [reorder, setReorder] = useState("0");

  const [adjItem, setAdjItem] = useState("");
  const [adjKind, setAdjKind] = useState<"receive" | "adjust" | "waste">("receive");
  const [adjQty, setAdjQty] = useState("");
  const [adjReason, setAdjReason] = useState("");

  const [recMenu, setRecMenu] = useState("");
  const [recStock, setRecStock] = useState("");
  const [recQty, setRecQty] = useState("");

  const load = useCallback(async () => {
    try {
      const [stock, lowStock, menuItems, comps] = await Promise.all([
        api<StockItem[]>("/inventory/items/"),
        api<StockItem[]>("/inventory/low-stock/"),
        api<MenuItem[]>("/catalog/items/"),
        api<RecipeComponent[]>("/inventory/recipe-components/"),
      ]);
      setItems(stock);
      setLow(lowStock);
      setMenu(menuItems);
      setRecipes(comps);
      setAdjItem((prev) => prev || stock[0]?.id || "");
      setRecMenu((prev) => prev || menuItems[0]?.id || "");
      setRecStock((prev) => prev || stock[0]?.id || "");
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  async function createItem(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/inventory/items/", {
        method: "POST",
        body: {
          name: name.trim(),
          unit,
          qty_on_hand: qty || "0",
          reorder_level: reorder || "0",
        },
      });
      setName("");
      setQty("0");
      setReorder("0");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function adjustStock(e: FormEvent) {
    e.preventDefault();
    if (!adjItem) return;
    setBusy(true);
    setError(null);
    try {
      const raw = Number(adjQty);
      if (!Number.isFinite(raw) || raw === 0) {
        throw new ApiError(400, "validation_error", "Qty required (non-zero)");
      }
      let qty_delta = raw;
      if (adjKind === "receive") qty_delta = Math.abs(raw);
      if (adjKind === "waste") qty_delta = -Math.abs(raw);

      await api(`/inventory/items/${adjItem}/adjust/`, {
        method: "POST",
        body: {
          kind: adjKind,
          qty_delta: String(qty_delta),
          reason: adjReason.trim(),
        },
      });
      setAdjQty("");
      setAdjReason("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Adjust failed");
    } finally {
      setBusy(false);
    }
  }

  async function linkRecipe(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/inventory/recipe-components/", {
        method: "POST",
        body: {
          menu_item_id: recMenu,
          stock_item_id: recStock,
          qty_per_sale: recQty,
        },
      });
      setRecQty("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Recipe link failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>
      {error ? <div className="error">{error}</div> : null}

      {low.length > 0 ? (
        <section className="panel" style={{ marginBottom: "1rem" }}>
          <h1>Low stock</h1>
          <p className="muted">
            {low.map((s) => `${s.name} (${s.qty_on_hand} ${s.unit})`).join(" · ")}
          </p>
        </section>
      ) : null}

      <div className="grid-2">
        <section className="panel">
          <h2>Add stock item</h2>
          <form onSubmit={createItem}>
            <div className="field">
              <label htmlFor="sname">Name</label>
              <input
                id="sname"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="sunit">Unit</label>
              <select id="sunit" value={unit} onChange={(e) => setUnit(e.target.value)}>
                {UNITS.map((u) => (
                  <option key={u} value={u}>
                    {u}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="sqty">Opening qty</label>
              <input
                id="sqty"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                inputMode="decimal"
              />
            </div>
            <div className="field">
              <label htmlFor="sreorder">Reorder level</label>
              <input
                id="sreorder"
                value={reorder}
                onChange={(e) => setReorder(e.target.value)}
                inputMode="decimal"
              />
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              Create stock
            </button>
          </form>
        </section>

        <section className="panel">
          <h2>Adjust qty</h2>
          <form onSubmit={adjustStock}>
            <div className="field">
              <label htmlFor="aitem">Item</label>
              <select
                id="aitem"
                value={adjItem}
                onChange={(e) => setAdjItem(e.target.value)}
                required
              >
                {items.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} · {s.qty_on_hand} {s.unit}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="akind">Kind</label>
              <select
                id="akind"
                value={adjKind}
                onChange={(e) =>
                  setAdjKind(e.target.value as "receive" | "adjust" | "waste")
                }
              >
                <option value="receive">Receive (+)</option>
                <option value="adjust">Adjust (+/−)</option>
                <option value="waste">Waste (−)</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="aqty">
                Qty {adjKind === "adjust" ? "(use − to reduce)" : ""}
              </label>
              <input
                id="aqty"
                value={adjQty}
                onChange={(e) => setAdjQty(e.target.value)}
                inputMode="decimal"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="areason">Reason</label>
              <input
                id="areason"
                value={adjReason}
                onChange={(e) => setAdjReason(e.target.value)}
                placeholder="optional"
              />
            </div>
            <button
              className="btn btn-primary"
              type="submit"
              disabled={busy || !adjItem}
            >
              Apply
            </button>
          </form>
        </section>
      </div>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>Stock</h2>
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>SKU</th>
              <th>On hand</th>
              <th>Reorder</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {items.map((s) => (
              <tr key={s.id}>
                <td>{s.name}</td>
                <td className="muted">{s.sku}</td>
                <td>
                  {s.qty_on_hand} {s.unit}
                </td>
                <td>
                  {s.reorder_level} {s.unit}
                </td>
                <td>{s.is_low_stock ? "low" : "ok"}</td>
              </tr>
            ))}
            {items.length === 0 ? (
              <tr>
                <td colSpan={5} className="muted">
                  No stock items yet
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </section>

      <div className="grid-2" style={{ marginTop: "1rem" }}>
        <section className="panel">
          <h2>Link recipe</h2>
          <p className="muted">Stock used when one menu item sells.</p>
          <form onSubmit={linkRecipe}>
            <div className="field">
              <label htmlFor="rmenu">Menu item</label>
              <select
                id="rmenu"
                value={recMenu}
                onChange={(e) => setRecMenu(e.target.value)}
                required
              >
                {menu.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="rstock">Stock item</label>
              <select
                id="rstock"
                value={recStock}
                onChange={(e) => setRecStock(e.target.value)}
                required
              >
                {items.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.unit})
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="rqty">Qty per sale</label>
              <input
                id="rqty"
                value={recQty}
                onChange={(e) => setRecQty(e.target.value)}
                placeholder="0.250"
                inputMode="decimal"
                required
              />
            </div>
            <button
              className="btn btn-primary"
              type="submit"
              disabled={busy || !recMenu || !recStock}
            >
              Link
            </button>
          </form>
        </section>

        <section className="panel">
          <h2>Recipes</h2>
          <table className="table">
            <thead>
              <tr>
                <th>Menu</th>
                <th>Stock</th>
                <th>Per sale</th>
              </tr>
            </thead>
            <tbody>
              {recipes.map((r) => (
                <tr key={r.id}>
                  <td>{r.menu_item_name}</td>
                  <td>{r.stock_item_name}</td>
                  <td>{r.qty_per_sale}</td>
                </tr>
              ))}
              {recipes.length === 0 ? (
                <tr>
                  <td colSpan={3} className="muted">
                    No recipe links
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </section>
      </div>
    </AdminShell>
  );
}

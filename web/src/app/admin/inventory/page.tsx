"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { AdminTabs } from "@/components/admin/AdminTabs";
import { api, ApiError } from "@/lib/admin/api";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import type { MenuItem, RecipeComponent, StockItem, StockMovement } from "@/lib/admin/types";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { formatDateTime } from "@/lib/datetime";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

const UNITS = ["pcs", "kg", "g", "L", "ml"];
const MOVE_KINDS = [
  { value: "", label: "All kinds" },
  { value: "receive", label: "Receive" },
  { value: "adjust", label: "Adjust" },
  { value: "waste", label: "Waste" },
  { value: "sale_deduct", label: "Sale deduct" },
  { value: "transfer_out", label: "Transfer out" },
  { value: "transfer_in", label: "Transfer in" },
];

type InventoryTab = "stock" | "adjust" | "history" | "recipes";

export default function InventoryPage() {
  const router = useRouter();
  const session = useAdminSession();
  const { confirm, dialog } = useConfirmDialog();
  const [tab, setTab] = useState<InventoryTab>("stock");
  const [items, setItems] = useState<StockItem[]>([]);
  const [low, setLow] = useState<StockItem[]>([]);
  const [menu, setMenu] = useState<MenuItem[]>([]);
  const [recipes, setRecipes] = useState<RecipeComponent[]>([]);
  const [movements, setMovements] = useState<StockMovement[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [name, setName] = useState("");
  const [unit, setUnit] = useState("pcs");
  const [qty, setQty] = useState("0");
  const [reorder, setReorder] = useState("0");
  const [cost, setCost] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [recipeFormOpen, setRecipeFormOpen] = useState(false);

  const [adjItem, setAdjItem] = useState("");
  const [adjKind, setAdjKind] = useState<"receive" | "adjust" | "waste">("receive");
  const [adjQty, setAdjQty] = useState("");
  const [adjReason, setAdjReason] = useState("");

  const [recMenu, setRecMenu] = useState("");
  const [recStock, setRecStock] = useState("");
  const [recQty, setRecQty] = useState("");

  const [histItem, setHistItem] = useState("");
  const [histKind, setHistKind] = useState("");

  const load = useCallback(async () => {
    try {
      const moveQs = new URLSearchParams({ limit: "100" });
      if (histItem) moveQs.set("stock_item", histItem);
      if (histKind) moveQs.set("kind", histKind);

      const [stock, lowStock, menuItems, comps, moves] = await Promise.all([
        api<StockItem[]>("/inventory/items/", { remember: true }),
        api<StockItem[]>("/inventory/low-stock/", { remember: true }),
        api<MenuItem[]>("/catalog/items/", { remember: true }),
        api<RecipeComponent[]>("/inventory/recipe-components/", { remember: true }),
        api<StockMovement[]>(`/inventory/movements/?${moveQs}`, { remember: true }),
      ]);
      setItems(stock);
      setLow(lowStock);
      setMenu(menuItems);
      setRecipes(comps);
      setMovements(moves);
      setAdjItem((prev) => prev || stock[0]?.id || "");
      setRecMenu((prev) => prev || menuItems[0]?.id || "");
      setRecStock((prev) => prev || stock[0]?.id || "");
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
    setLoaded(true);
  }, [histItem, histKind, router]);

  useRememberedRefresh(load);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  function resetItemForm() {
    setEditingId(null);
    setName("");
    setUnit("pcs");
    setQty("0");
    setReorder("0");
    setCost("");
    setFormOpen(false);
  }

  function openAddStock() {
    setEditingId(null);
    setName("");
    setUnit("pcs");
    setQty("0");
    setReorder("0");
    setCost("");
    setFormOpen(true);
    setTab("stock");
  }

  function startEditItem(item: StockItem) {
    setTab("stock");
    setEditingId(item.id);
    setName(item.name);
    setUnit(item.unit);
    setQty(item.qty_on_hand);
    setReorder(item.reorder_level);
    setCost(item.cost_per_unit ?? "");
    setFormOpen(true);
  }

  async function saveItem(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (editingId) {
        await api(`/inventory/items/${editingId}/`, {
          method: "PATCH",
          body: {
            name: name.trim(),
            unit,
            reorder_level: reorder || "0",
            cost_per_unit: cost.trim() === "" ? null : cost,
          },
        });
      } else {
        await api("/inventory/items/", {
          method: "POST",
          body: {
            name: name.trim(),
            unit,
            qty_on_hand: qty || "0",
            reorder_level: reorder || "0",
            cost_per_unit: cost.trim() === "" ? null : cost,
          },
        });
      }
      resetItemForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function removeItem(item: StockItem) {
    const ok = await confirm({
      title: `Remove “${item.name}” from inventory?`,
      body: "Soft delete — the item is hidden, its history is kept.",
      confirmLabel: "Remove item",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/inventory/items/${item.id}/`, { method: "DELETE" });
      if (editingId === item.id) resetItemForm();
      if (adjItem === item.id) setAdjItem("");
      if (recStock === item.id) setRecStock("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Remove failed");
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

  async function notifyLowStock() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const data = await api<{
        queued: boolean;
        channel: string;
        count: number;
        subject: string;
      }>("/inventory/low-stock/notify/", { method: "POST", body: {} });
      setNotice(
        `Stub logged (${data.channel}): ${data.subject} · ${data.count} item(s)`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Notify failed");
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
      setRecipeFormOpen(false);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Recipe link failed");
    } finally {
      setBusy(false);
    }
  }

  function openAddRecipe() {
    setRecipeFormOpen(true);
    setTab("recipes");
  }

  function closeRecipeForm() {
    setRecipeFormOpen(false);
  }

  return (
    <>
      {dialog}
      {error ? <div className="error">{error}</div> : null}
      {notice ? <p className="muted">{notice}</p> : null}

      {low.length > 0 ? (
        <section className="panel" style={{ marginBottom: "1rem" }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              gap: "0.75rem",
              flexWrap: "wrap",
              alignItems: "baseline",
            }}
          >
            <div>
              <h2 style={{ margin: 0 }}>Low stock</h2>
              <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                {low.map((s) => `${s.name} (${s.qty_on_hand} ${s.unit})`).join(" · ")}
              </p>
            </div>
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={() => void notifyLowStock()}
              icon="mail"
              label="Email alert"
              showLabel
            />
          </div>
        </section>
      ) : null}

      <AdminTabs
        label="Inventory sections"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "stock", label: "Stock", count: items.length },
          { id: "adjust", label: "Adjust" },
          { id: "history", label: "History", count: movements.length },
          { id: "recipes", label: "Recipes", count: recipes.length },
        ]}
      />

      {tab === "stock" ? (
        <div className="admin-tab-panel">
          <section className="panel">
              <div className="admin-panel-head">
                <h2>Stock</h2>
                {items.length > 0 ? (
                  <AdminAction
                    type="button"
                    className="btn btn-primary"
                    icon="plus"
                    label="Add stock"
                    showLabel
                    disabled={busy}
                    onClick={openAddStock}
                  />
                ) : null}
              </div>
              {!loaded ? (
                <AdminListSkeleton />
              ) : items.length === 0 ? (
                <AdminEmptyState
                  icon="inventory"
                  title="No stock items yet"
                  description="Add ingredients and supplies you track on hand."
                  actionLabel="Add stock"
                  onAction={openAddStock}
                />
              ) : (
                <div className="admin-table-region">
                  <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
                  <div className="admin-table-scroll" role="region" aria-label="Stock levels" tabIndex={0}>
                    <table className="table">
                      <thead>
                        <tr>
                          <th>Name</th>
                          <th>SKU</th>
                          <th>On hand</th>
                          <th>Reorder</th>
                          <th>Status</th>
                          <th className="admin-actions-heading">Actions</th>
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
                            <td><span className="admin-status" data-status={s.is_low_stock ? "low" : "ok"}>{s.is_low_stock ? "Low stock" : "In stock"}</span></td>
                            <td>
                              <div style={{ display: "flex", gap: "0.35rem" }}>
                                <AdminAction
                                  type="button"
                                  className="btn btn-ghost"
                                  disabled={busy}
                                  onClick={() => startEditItem(s)}
                                  icon="edit"
                                  label={`Edit · ${s.name}`}
                                />
                                <AdminAction
                                  type="button"
                                  className="btn btn-danger"
                                  disabled={busy}
                                  onClick={() => void removeItem(s)}
                                  icon="trash"
                                  label={`Remove · ${s.name}`}
                                />
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </section>
        </div>
      ) : null}

      {tab === "adjust" ? (
        <div className="admin-tab-panel">
          <section className="panel" style={{ maxWidth: 480 }}>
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
              <AdminAction
                className="btn btn-primary"
                type="submit"
                disabled={busy || !adjItem}
                icon="check"
                label="Apply"
              />
            </form>
          </section>
        </div>
      ) : null}

      {tab === "history" ? (
        <div className="admin-tab-panel">
          <section className="panel">
            <h2>Movement history</h2>
            <p className="muted">Latest ledger rows (receive / adjust / waste / sale deduct).</p>
            <div
              style={{
                display: "flex",
                gap: "0.75rem",
                flexWrap: "wrap",
                marginBottom: "0.75rem",
              }}
            >
              <div className="field" style={{ margin: 0, minWidth: "10rem" }}>
                <label htmlFor="hitem">Item</label>
                <select
                  id="hitem"
                  value={histItem}
                  onChange={(e) => setHistItem(e.target.value)}
                >
                  <option value="">All items</option>
                  {items.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field" style={{ margin: 0, minWidth: "10rem" }}>
                <label htmlFor="hkind">Kind</label>
                <select
                  id="hkind"
                  value={histKind}
                  onChange={(e) => setHistKind(e.target.value)}
                >
                  {MOVE_KINDS.map((k) => (
                    <option key={k.value || "all"} value={k.value}>
                      {k.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="admin-table-region">
              <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
              <div className="admin-table-scroll" role="region" aria-label="Movement history" tabIndex={0}>
                <table className="table">
                  <thead>
                    <tr>
                      <th>When</th>
                      <th>Item</th>
                      <th>Kind</th>
                      <th>Delta</th>
                      <th>After</th>
                      <th>Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {movements.map((m) => (
                      <tr key={m.id}>
                        <td className="muted">
                          {formatDateTime(m.created_at, "—", {
                            year: undefined,
                            month: "short",
                            day: "numeric",
                          })}
                        </td>
                        <td>{m.stock_item_name}</td>
                        <td>{m.kind}</td>
                        <td>
                          {m.qty_delta} {m.stock_item_unit}
                        </td>
                        <td>
                          {m.qty_after} {m.stock_item_unit}
                        </td>
                        <td className="muted">{m.reason || "—"}</td>
                      </tr>
                    ))}
                    {movements.length === 0 ? (
                      <tr>
                        <td colSpan={6}>
                          {!loaded ? (
                            <AdminListSkeleton />
                          ) : (
                            <AdminEmptyState
                              icon="inventory"
                              title="No movements yet"
                              description="Adjust or receive stock to create ledger rows."
                            />
                          )}
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        </div>
      ) : null}

      {tab === "recipes" ? (
        <div className="admin-tab-panel">
          <section className="panel">
              <div className="admin-panel-head">
                <h2>Recipes</h2>
                {recipes.length > 0 ? (
                  <AdminAction
                    type="button"
                    className="btn btn-primary"
                    icon="plus"
                    label="Add recipe"
                    showLabel
                    disabled={busy}
                    onClick={openAddRecipe}
                  />
                ) : null}
              </div>
              {!loaded ? (
                <AdminListSkeleton />
              ) : recipes.length === 0 ? (
                <AdminEmptyState
                  icon="link"
                  title="No recipe links"
                  description="Link menu dishes to stock so sales deduct inventory."
                  actionLabel="Add recipe"
                  onAction={openAddRecipe}
                />
              ) : (
              <div className="admin-table-region">
                <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
                <div className="admin-table-scroll" role="region" aria-label="Recipes" tabIndex={0}>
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
                    </tbody>
                  </table>
                </div>
              </div>
              )}
            </section>
        </div>
      ) : null}

      <AdminDrawer
        open={formOpen}
        title={editingId ? "Edit stock item" : "Add stock item"}
        onClose={resetItemForm}
      >
        <form onSubmit={saveItem}>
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
            <select id="sunit" value={unit} onChange={(e) => setUnit(e.target.value)} required>
              {[...UNITS, ...(UNITS.includes(unit) ? [] : [unit])].filter(Boolean).map((u) => (
                <option key={u} value={u}>
                  {u}
                </option>
              ))}
            </select>
          </div>
          {editingId ? (
            <p className="muted" style={{ marginTop: 0 }}>
              On hand: {qty} {unit}. Change qty with <strong>Adjust</strong> tab.
            </p>
          ) : (
            <div className="field">
              <label htmlFor="sqty">Opening qty</label>
              <input
                id="sqty"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                inputMode="decimal"
              />
            </div>
          )}
          <div className="field">
            <label htmlFor="sreorder">Reorder level</label>
            <input
              id="sreorder"
              value={reorder}
              onChange={(e) => setReorder(e.target.value)}
              inputMode="decimal"
            />
          </div>
          <div className="field">
            <label htmlFor="scost">Unit cost (optional)</label>
            <input
              id="scost"
              value={cost}
              onChange={(e) => setCost(e.target.value)}
              inputMode="decimal"
              placeholder="e.g. 200.00"
            />
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction
              className="btn btn-primary"
              type="submit"
              disabled={busy}
              icon={editingId ? "save" : "plus"}
              label={editingId ? "Save item" : "Add stock"}
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={resetItemForm}
              icon="close"
              label="Cancel"
              showLabel
            />
          </div>
        </form>
      </AdminDrawer>

      <AdminDrawer open={recipeFormOpen} title="Link recipe" onClose={closeRecipeForm}>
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
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction
              className="btn btn-primary"
              type="submit"
              disabled={busy || !recMenu || !recStock}
              icon="link"
              label="Add recipe"
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={closeRecipeForm}
              icon="close"
              label="Cancel"
              showLabel
            />
          </div>
        </form>
      </AdminDrawer>
    </>
  );
}

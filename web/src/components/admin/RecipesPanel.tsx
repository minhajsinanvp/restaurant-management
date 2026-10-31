"use client";

import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import {
  costPercent,
  groupRecipes,
  lineCost,
  nextFreeStock,
  RECIPE_MAX_ROWS,
  recipeBody,
  type RecipeDish,
  recipePrice,
  type RecipeRow,
  recipeRowsError,
  rowsCost,
  rowsForDish,
  newRowKey,
  stockOptions,
  validQty,
} from "@/lib/admin/recipes";
import type { MenuItem, RecipeComponent, StockItem } from "@/lib/admin/types";
import { formatCurrency } from "@/lib/money";
import type { ConfirmOptions } from "@/lib/ui/useConfirmDialog";

import { AdminAction } from "./AdminAction";
import { AdminDrawer } from "./AdminDrawer";
import { AdminEmptyState } from "./AdminEmptyState";
import { AdminListSkeleton } from "./AdminListSkeleton";

type Props = {
  loaded: boolean;
  menu: MenuItem[];
  stock: StockItem[];
  components: RecipeComponent[];
  /** Reload the page's lists after a save or delete. */
  onChanged: () => Promise<void>;
  confirm: (options: ConfirmOptions) => Promise<boolean>;
};

function ingredientWord(n: number): string {
  return `${n} ingredient${n === 1 ? "" : "s"}`;
}

/**
 * Admin → Stock → Recipes: one row per dish, one form per dish's whole recipe
 * (docs/v2/types/inventory.md § Recipe per dish).
 */
export function RecipesPanel({ loaded, menu, stock, components, onChanged, confirm }: Props) {
  const dishes = useMemo(() => groupRecipes(components, menu), [components, menu]);
  const currency = menu[0]?.currency_code || stock[0]?.currency_code || "INR";

  const [open, setOpen] = useState(false);
  const [dishId, setDishId] = useState("");
  const [rows, setRows] = useState<RecipeRow[]>([]);
  const [addedKey, setAddedKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const rowsRef = useRef<HTMLDivElement>(null);

  // A new ingredient row: straight to its quantity (the ingredient is already picked).
  useEffect(() => {
    if (!addedKey) return;
    rowsRef.current?.querySelector<HTMLInputElement>(`input[data-row="${addedKey}"]`)?.focus();
  }, [addedKey]);

  const dish = dishes.find((d) => d.menuItemId === dishId) ?? null;
  const editing = dish !== null;
  const options = useMemo(() => stockOptions(stock, dish), [stock, dish]);
  const optionById = useMemo(() => new Map(options.map((o) => [o.id, o])), [options]);
  const menuItem = menu.find((m) => m.id === dishId) ?? null;
  const price = menuItem ? recipePrice(menuItem) : null;
  const live = rowsCost(rows, options);
  const livePct = costPercent(live.cost, price?.amount, live.costed > 0);
  const hasRecipe = useMemo(() => new Set(dishes.map((d) => d.menuItemId)), [dishes]);

  function rowsWithFirstStock(d: RecipeDish | null): RecipeRow[] {
    const next = rowsForDish(d);
    if (d) return next;
    return next.map((r) => ({ ...r, stockItemId: nextFreeStock([], stockOptions(stock, null)) }));
  }

  function openFor(id: string) {
    const d = dishes.find((x) => x.menuItemId === id) ?? null;
    setDishId(id);
    setRows(rowsWithFirstStock(d));
    setAddedKey(null);
    setFormError(null);
    setNotice(null);
    setOpen(true);
  }

  function openNew() {
    const first = menu.find((m) => !hasRecipe.has(m.id)) ?? menu[0];
    openFor(first?.id ?? "");
  }

  function pickDish(id: string) {
    const target = dishes.find((x) => x.menuItemId === id) ?? null;
    // A dish with a recipe opens its rows; a new one keeps what is being typed for a new recipe.
    if (target || editing) setRows(rowsWithFirstStock(target));
    setDishId(id);
    setFormError(null);
  }

  function updateRow(key: string, patch: Partial<RecipeRow>) {
    setRows((prev) => prev.map((r) => (r.key === key ? { ...r, ...patch } : r)));
    setFormError(null);
  }

  function addRow() {
    const key = newRowKey();
    setRows((prev) => [...prev, { key, stockItemId: nextFreeStock(prev, options), qty: "" }]);
    setAddedKey(key);
    setFormError(null);
  }

  function removeRow(key: string) {
    setRows((prev) => prev.filter((r) => r.key !== key));
    setFormError(null);
  }

  function close() {
    setOpen(false);
    setFormError(null);
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!dishId) {
      setFormError("Choose a dish.");
      return;
    }
    const problem = recipeRowsError(rows, options);
    if (problem) {
      setFormError(problem);
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      await api(`/inventory/recipes/${dishId}/`, { method: "PUT", body: recipeBody(rows) });
      setOpen(false);
      setNotice(`Recipe saved · ${menuItem?.name ?? "dish"}`);
      await onChanged();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function remove(d: RecipeDish) {
    const ok = await confirm({
      title: `Delete the recipe of “${d.name}”?`,
      body: "Sales of this dish stop taking stock. Stock already taken by past sales stays as it is, and Profit per item shows no cost for this dish.",
      confirmLabel: "Delete recipe",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api(`/inventory/recipes/${d.menuItemId}/`, { method: "DELETE" });
      setNotice(`Recipe deleted · ${d.name}`);
      await onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed");
    } finally {
      setBusy(false);
    }
  }

  const used = new Set(rows.map((r) => r.stockItemId).filter(Boolean));

  return (
    <div className="admin-tab-panel">
      <section className="panel">
        <div className="admin-panel-head">
          <h2>Recipes</h2>
          {dishes.length > 0 ? (
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="plus"
              label="Add recipe"
              showLabel
              disabled={busy || menu.length === 0}
              onClick={openNew}
            />
          ) : null}
        </div>
        {error ? <div className="error">{error}</div> : null}
        {notice ? (
          <p className="muted" role="status">
            {notice}
          </p>
        ) : null}
        {!loaded ? (
          <AdminListSkeleton />
        ) : dishes.length === 0 ? (
          <AdminEmptyState
            icon="link"
            title="No recipes yet"
            description="Link a dish to the stock it uses, so every sale takes it off stock."
            actionLabel="Add recipe"
            onAction={openNew}
          />
        ) : (
          <div className="admin-table-region">
            <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
            <div className="admin-table-scroll" role="region" aria-label="Recipes" tabIndex={0}>
              <table className="table recipe-list">
                <thead>
                  <tr>
                    <th>Dish</th>
                    <th>Dish cost</th>
                    <th className="admin-actions-heading">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {dishes.map((d) => {
                    const costed = d.missingCost < d.lines.length;
                    return (
                      <tr key={d.menuItemId}>
                        <td>
                          {d.name}
                          <span className="recipe-sub">
                            {ingredientWord(d.lines.length)} ·{" "}
                            {d.lines.map((l) => (l.isActive ? l.name : `${l.name} (removed)`)).join(", ")}
                          </span>
                        </td>
                        <td>
                          {costed ? formatCurrency(d.cost, d.price?.currency || currency) : "—"}
                          {d.pct != null && d.price ? (
                            <span className="recipe-sub">
                              {d.pct}% of {formatCurrency(d.price.amount, d.price.currency)}
                              {d.price.size ? ` (${d.price.size})` : ""}
                            </span>
                          ) : null}
                          {d.missingCost > 0 ? (
                            <span className="recipe-sub" data-tone="warn">
                              {costed ? `No cost for ${d.missingCost}` : "No unit costs"}
                            </span>
                          ) : null}
                        </td>
                        <td>
                          <div style={{ display: "flex", gap: "0.35rem" }}>
                            <AdminAction
                              type="button"
                              className="btn btn-ghost"
                              disabled={busy}
                              onClick={() => openFor(d.menuItemId)}
                              icon="edit"
                              label={`Edit recipe · ${d.name}`}
                            />
                            <AdminAction
                              type="button"
                              className="btn btn-danger"
                              disabled={busy}
                              onClick={() => void remove(d)}
                              icon="trash"
                              label={`Delete recipe · ${d.name}`}
                            />
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      <AdminDrawer open={open} title={editing ? "Edit recipe" : "Add recipe"} onClose={close} wide>
        <p className="muted" style={{ marginTop: 0 }}>
          Stock one plate uses. Every sale takes it off stock.
        </p>
        <form onSubmit={save} noValidate>
          <div className="field">
            <label htmlFor="recipe-dish">Dish</label>
            <select id="recipe-dish" value={dishId} onChange={(e) => pickDish(e.target.value)} disabled={busy}>
              {menu.length === 0 ? <option value="">No dishes on the menu</option> : null}
              {menu.map((m) => {
                const p = recipePrice(m);
                return (
                  <option key={m.id} value={m.id}>
                    {m.name} — {formatCurrency(p.amount, p.currency)}
                    {hasRecipe.has(m.id) ? " · has recipe" : ""}
                  </option>
                );
              })}
            </select>
            {price?.size ? (
              <span className="recipe-sub">
                For one {price.size} plate. Other sizes use their recipe share (Menu → sizes).
              </span>
            ) : null}
          </div>

          {options.length === 0 ? (
            <p className="muted">No stock items yet. Add them on the Stock tab first.</p>
          ) : null}

          <div className="recipe-rows-head" aria-hidden="true">
            <span>Ingredient</span>
            <span>Qty per plate</span>
            <span>Unit</span>
            <span className="recipe-row-cost">Cost</span>
            <span />
          </div>
          <div ref={rowsRef}>
          {rows.map((row, idx) => {
            const opt = optionById.get(row.stockItemId);
            const n = idx + 1;
            const cost = opt && validQty(row.qty) ? lineCost(row.qty.trim(), opt.costPerUnit) : undefined;
            return (
              <div className="recipe-row" key={row.key}>
                <select
                  aria-label={`Ingredient, row ${n}`}
                  value={row.stockItemId}
                  disabled={busy}
                  onChange={(e) => updateRow(row.key, { stockItemId: e.target.value })}
                >
                  <option value="">Choose…</option>
                  {options
                    .filter((o) => o.isActive || o.id === row.stockItemId)
                    .map((o) => (
                      <option key={o.id} value={o.id} disabled={used.has(o.id) && o.id !== row.stockItemId}>
                        {o.isActive ? o.name : `${o.name} (removed)`}
                      </option>
                    ))}
                </select>
                <input
                  aria-label={`Qty per plate, row ${n}`}
                  value={row.qty}
                  onChange={(e) => updateRow(row.key, { qty: e.target.value })}
                  inputMode="decimal"
                  placeholder="0.250"
                  data-row={row.key}
                  disabled={busy}
                />
                <span className="recipe-row-unit">{opt?.unit ?? ""}</span>
                <span className="recipe-row-cost">
                  {cost === undefined ? "—" : cost === null ? <span className="recipe-sub" data-tone="warn">no cost</span> : formatCurrency(cost, currency)}
                </span>
                <AdminAction
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy || rows.length <= 1}
                  onClick={() => removeRow(row.key)}
                  icon="close"
                  label={`Remove ${opt?.name ?? "row"} (row ${n})`}
                />
              </div>
            );
          })}
          </div>
          <AdminAction
            type="button"
            className="btn btn-secondary"
            disabled={busy || rows.length >= RECIPE_MAX_ROWS || options.length === 0}
            onClick={addRow}
            icon="plus"
            label="Add ingredient"
            showLabel
          />

          <div className="recipe-total" aria-live="polite">
            <span>
              Dish cost <strong>{formatCurrency(live.cost, price?.currency || currency)}</strong>
            </span>
            <span className="recipe-total-pct">
              {livePct != null && price
                ? `${livePct}% of ${formatCurrency(price.amount, price.currency)}${price.size ? ` (${price.size})` : ""}`
                : price
                  ? `— of ${formatCurrency(price.amount, price.currency)}`
                  : ""}
            </span>
          </div>
          {live.missingCost > 0 ? (
            <p className="recipe-sub" data-tone="warn" style={{ marginTop: "-0.35rem" }}>
              No unit cost for {ingredientWord(live.missingCost)}, so the dish cost is short. Set it on the Stock tab
              (Edit → Unit cost).
            </p>
          ) : null}

          {formError ? (
            <div className="error" role="alert">
              {formError}
            </div>
          ) : null}
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction
              className="btn btn-primary"
              type="submit"
              disabled={busy || !dishId}
              icon="save"
              label="Save recipe"
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={close}
              icon="close"
              label="Cancel"
              showLabel
            />
          </div>
        </form>
      </AdminDrawer>
    </div>
  );
}

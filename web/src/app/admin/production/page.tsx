"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { api, ApiError } from "@/lib/admin/api";
import {
  costPct,
  draftRows,
  emptyRow,
  MAX_LINES,
  type MakeMode,
  makeModeLabel,
  plateCost,
  type ProductionDishDetail,
  type ProductionDishSummary,
  type ProductionSize,
  type RecipeRowDraft,
  rowsError,
  saveLines,
  stockInfoMap,
  type StockCostInfo,
  validQty,
} from "@/lib/admin/production";
import type { StockItem } from "@/lib/admin/types";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { formatCurrency } from "@/lib/money";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

const MAIN = "main";

function sizeKey(variantId: string | null): string {
  return variantId ?? MAIN;
}

function share(size: ProductionSize | undefined): number {
  const n = Number(size?.recipe_share ?? 1);
  return Number.isFinite(n) && n > 0 ? n : 1;
}

function shareText(n: number): string {
  return `× ${Number(n.toFixed(3))}`;
}

/** "₹36 · 33%" for one size in the list. */
function sizeCostText(s: ProductionSize, currency: string): string {
  if (s.missing_costs.length) return `no cost for ${s.missing_costs.join(", ")}`;
  if (s.cost_normal === null) return "—";
  const pct = s.cost_pct === null ? "" : ` · ${Number(s.cost_pct)}%`;
  return `${formatCurrency(s.cost_normal, currency)}${pct}`;
}

type RowsEditorProps = {
  label: string;
  rows: RecipeRowDraft[];
  stock: StockItem[];
  info: Map<string, StockCostInfo>;
  currency: string;
  busy: boolean;
  onChange: (rows: RecipeRowDraft[]) => void;
};

/** Ingredient rows with a lowest / normal / highest amount per plate and a live line cost. */
function RowsEditor({ label, rows, stock, info, currency, busy, onChange }: RowsEditorProps) {
  const used = new Set(rows.map((r) => r.stockItemId).filter(Boolean));
  const active = stock.filter((s) => s.is_active);

  function patch(key: string, change: Partial<RecipeRowDraft>) {
    onChange(rows.map((r) => (r.key === key ? { ...r, ...change } : r)));
  }

  function add() {
    const free = active.find((s) => !used.has(s.id));
    onChange([...rows, emptyRow(free?.id ?? "")]);
  }

  return (
    <div className="prod-rows">
      {rows.length === 0 ? <p className="muted prod-rows-empty">No ingredients yet.</p> : null}
      {rows.map((row, idx) => {
        const n = idx + 1;
        const s = info.get(row.stockItemId);
        const cost =
          s && validQty(row.normal)
            ? s.usableCost === null
              ? null
              : Number(row.normal) * s.usableCost
            : undefined;
        return (
          <div className="prod-row" key={row.key}>
            <select
              aria-label={`${label}: ingredient, row ${n}`}
              value={row.stockItemId}
              disabled={busy}
              onChange={(e) => patch(row.key, { stockItemId: e.target.value })}
            >
              <option value="">Choose…</option>
              {active.map((o) => (
                <option key={o.id} value={o.id} disabled={used.has(o.id) && o.id !== row.stockItemId}>
                  {o.name}
                </option>
              ))}
              {s && !s.isActive ? <option value={row.stockItemId}>{s.name} (removed)</option> : null}
            </select>
            {/* Labels sit right above their own boxes, in every row. */}
            <span className="prod-row-label" aria-hidden="true">Lowest</span>
            <span className="prod-row-label" aria-hidden="true">Normal</span>
            <span className="prod-row-label" aria-hidden="true">Highest</span>
            <span className="prod-row-label prod-row-label--unit" aria-hidden="true">Unit</span>
            <span className="prod-row-label prod-row-label--cost" aria-hidden="true">Cost</span>
            <span aria-hidden="true" />
            <input
              aria-label={`${label}: lowest amount, row ${n}`}
              value={row.low}
              placeholder={row.normal || "same"}
              inputMode="decimal"
              disabled={busy}
              onChange={(e) => patch(row.key, { low: e.target.value })}
            />
            <input
              aria-label={`${label}: normal amount, row ${n}`}
              value={row.normal}
              placeholder="0.200"
              inputMode="decimal"
              disabled={busy}
              onChange={(e) => patch(row.key, { normal: e.target.value })}
            />
            <input
              aria-label={`${label}: highest amount, row ${n}`}
              value={row.high}
              placeholder={row.normal || "same"}
              inputMode="decimal"
              disabled={busy}
              onChange={(e) => patch(row.key, { high: e.target.value })}
            />
            <span className="prod-row-unit">{s?.unit ?? ""}</span>
            <span className="prod-row-cost">
              {cost === undefined ? (
                "—"
              ) : cost === null ? (
                <span className="recipe-sub" data-tone="warn">no cost</span>
              ) : (
                formatCurrency(cost, currency)
              )}
            </span>
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={() => onChange(rows.filter((r) => r.key !== row.key))}
              icon="close"
              label={`Remove ${s?.name ?? "row"} (${label}, row ${n})`}
            />
          </div>
        );
      })}
      <AdminAction
        type="button"
        className="btn btn-secondary"
        disabled={busy || active.length === 0}
        onClick={add}
        icon="plus"
        label="Add ingredient"
        showLabel
      />
    </div>
  );
}

/**
 * Admin › Production › Recipes (production-vs-sales.md § 1. Setup): what each dish is made of,
 * as a range per plate, per size, and what one plate costs. Shop owner / shop admin only;
 * the module switch (`inventory.production`) is checked by the shell like every other page.
 */
export default function ProductionPage() {
  const router = useRouter();
  const session = useAdminSession();
  const { confirm, dialog } = useConfirmDialog();
  const [dishes, setDishes] = useState<ProductionDishSummary[]>([]);
  const [stock, setStock] = useState<StockItem[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState("");

  const [detail, setDetail] = useState<ProductionDishDetail | null>(null);
  const [mode, setMode] = useState<MakeMode>("piece");
  const [extra, setExtra] = useState("");
  const [rows, setRows] = useState<Record<string, RecipeRowDraft[]>>({});
  const [own, setOwn] = useState<Record<string, boolean>>({});
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [list, items] = await Promise.all([
        api<ProductionDishSummary[]>("/production/recipes/"),
        api<StockItem[]>("/inventory/items/"),
      ]);
      setDishes(list);
      setStock(items);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
    setLoaded(true);
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? dishes.filter((d) => `${d.name} ${d.category}`.toLowerCase().includes(q)) : dishes;
  }, [dishes, search]);
  const withRecipe = dishes.filter((d) => d.has_recipe).length;

  const info = useMemo(() => stockInfoMap(stock, detail?.lines ?? []), [stock, detail]);
  const currency = detail?.currency_code || dishes[0]?.currency_code || "INR";
  const hasSizes = (detail?.sizes ?? []).some((s) => s.variant_id !== null);
  const extraNum = validQty(extra) ? Number(extra) : 0;

  async function openDish(id: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const d = await api<ProductionDishDetail>(`/production/recipes/${id}/`);
      const next: Record<string, RecipeRowDraft[]> = { [MAIN]: draftRows(d.lines, null) };
      const ownNext: Record<string, boolean> = {};
      for (const s of d.sizes) {
        if (s.variant_id === null) continue;
        next[s.variant_id] = draftRows(d.lines, s.variant_id);
        ownNext[s.variant_id] = next[s.variant_id].length > 0;
      }
      if (next[MAIN].length === 0 && !d.has_recipe) next[MAIN] = [emptyRow(stock.find((s) => s.is_active)?.id ?? "")];
      setDetail(d);
      setMode(d.make_mode);
      setExtra(Number(d.extra_cost_per_sale) ? String(Number(d.extra_cost_per_sale)) : "");
      setRows(next);
      setOwn(ownNext);
      setFormError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open the recipe");
    } finally {
      setBusy(false);
    }
  }

  function close() {
    setDetail(null);
    setFormError(null);
  }

  function setSizeRows(key: string, next: RecipeRowDraft[]) {
    setRows((prev) => ({ ...prev, [key]: next }));
    setFormError(null);
  }

  function toggleOwn(variantId: string, on: boolean) {
    setOwn((prev) => ({ ...prev, [variantId]: on }));
    // A size switched to its own recipe starts from the main recipe × its share.
    if (on && (rows[variantId] ?? []).length === 0) {
      const size = detail?.sizes.find((s) => s.variant_id === variantId);
      const k = share(size);
      const scale = (v: string) => (validQty(v) ? String(Number((Number(v) * k).toFixed(3))) : v);
      setSizeRows(
        variantId,
        (rows[MAIN] ?? []).map((r) => ({ ...emptyRow(r.stockItemId), low: scale(r.low), normal: scale(r.normal), high: scale(r.high) })),
      );
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    const sizes = detail.sizes.filter((s) => s.variant_id !== null);
    const groups: { label: string; variantId: string | null; rows: RecipeRowDraft[] }[] = [
      { label: hasSizes ? "Main recipe" : "Recipe", variantId: null, rows: rows[MAIN] ?? [] },
      ...sizes
        .filter((s) => own[s.variant_id as string])
        .map((s) => ({ label: s.name, variantId: s.variant_id, rows: rows[s.variant_id as string] ?? [] })),
    ];
    for (const g of groups) {
      const problem = rowsError(g.rows, info, g.label);
      if (problem) {
        setFormError(problem);
        return;
      }
    }
    if (extra.trim() && !(Number(extra) >= 0)) {
      setFormError("Other cost per plate must be a number (0 or more).");
      return;
    }
    const lines = groups.flatMap((g) => saveLines(g.variantId, g.rows));
    if (lines.length > MAX_LINES) {
      setFormError(`A recipe can have at most ${MAX_LINES} lines.`);
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      await api(`/production/recipes/${detail.menu_item_id}/`, {
        method: "PUT",
        body: { make_mode: mode, extra_cost_per_sale: extra.trim() || "0", lines },
      });
      setNotice(`Recipe saved · ${detail.name}`);
      setDetail(null);
      await load();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function remove(d: ProductionDishSummary) {
    const ok = await confirm({
      title: `Delete the recipe of “${d.name}”?`,
      body: "Its ingredients, sizes and other cost are removed. Profit per item shows no cost for this dish until you add a recipe again.",
      confirmLabel: "Delete recipe",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api(`/production/recipes/${d.menu_item_id}/`, { method: "DELETE" });
      setNotice(`Recipe deleted · ${d.name}`);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed");
    } finally {
      setBusy(false);
    }
  }

  function totalFor(size: ProductionSize | undefined, variantId: string | null) {
    const ownRows = variantId !== null && own[variantId];
    const k = variantId === null ? 1 : share(size);
    const cost = ownRows
      ? plateCost(rows[variantId] ?? [], info, 1, extraNum, k)
      : plateCost(rows[MAIN] ?? [], info, k, extraNum, k);
    const price = size?.price ?? null;
    const pct = costPct(cost.normal, price);
    return (
      <div className="recipe-total prod-total" aria-live="polite">
        <span>
          Plate cost <strong>{formatCurrency(cost.normal, currency)}</strong>
          {cost.min !== cost.max ? (
            <span className="muted">
              {" "}
              ({formatCurrency(cost.min, currency)} – {formatCurrency(cost.max, currency)})
            </span>
          ) : null}
        </span>
        <span className="recipe-total-pct">
          {pct !== null && price ? `${pct}% of ${formatCurrency(price, currency)}` : ""}
        </span>
        {cost.missing.length ? (
          <span className="recipe-sub" data-tone="warn" style={{ flexBasis: "100%" }}>
            No unit cost for {cost.missing.join(", ")}, so this is short. Set it in{" "}
            <Link href="/admin/inventory">Stock</Link> (Edit → Unit cost).
          </span>
        ) : null}
      </div>
    );
  }

  const mainSize = detail?.sizes.find((s) => s.variant_id === null) ?? detail?.sizes.find((s) => share(s) === 1);

  return (
    <>
      {dialog}
      {error ? <div className="error">{error}</div> : null}
      {notice ? (
        <p className="muted" role="status">
          {notice}
        </p>
      ) : null}

      <section className="panel">
        <div className="admin-panel-head">
          <h2>
            Recipes{" "}
            <span className="muted" style={{ fontWeight: 400, fontSize: "0.9rem" }}>
              {withRecipe} of {dishes.length} dishes
            </span>
          </h2>
          <input
            type="search"
            className="prod-search"
            placeholder="Search dishes"
            aria-label="Search dishes"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <p className="muted" style={{ marginTop: 0 }}>
          What one plate uses, after cleaning, as a range. Sales do not take stock out; these recipes show what
          the kitchen should use and what a plate costs.
        </p>
        {!loaded ? (
          <AdminListSkeleton />
        ) : dishes.length === 0 ? (
          <AdminEmptyState
            icon="menu"
            title="No dishes yet"
            description="Add dishes in Menu first, then set what each one is made of here."
            actionLabel="Open Menu"
            onAction={() => router.push("/admin/menu")}
          />
        ) : stock.filter((s) => s.is_active).length === 0 ? (
          <AdminEmptyState
            icon="inventory"
            title="No stock items yet"
            description="Add the things you buy (rice, chicken, onion…) with their cost and usable %, then set recipes here."
            actionLabel="Open Stock"
            onAction={() => router.push("/admin/inventory")}
          />
        ) : (
          <div className="admin-table-region">
            <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
            <div className="admin-table-scroll" role="region" aria-label="Recipes" tabIndex={0}>
              <table className="table recipe-list">
                <thead>
                  <tr>
                    <th>Dish</th>
                    <th>Made as</th>
                    <th>Plate cost · % of price</th>
                    <th className="admin-actions-heading">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((d) => (
                    <tr key={d.menu_item_id}>
                      <td>
                        {d.name}
                        <span className="recipe-sub">{d.category}</span>
                      </td>
                      <td>{d.has_recipe ? makeModeLabel(d.make_mode) : <span className="muted">—</span>}</td>
                      <td>
                        {!d.has_recipe ? (
                          <span className="admin-status" data-status="reserved">No recipe</span>
                        ) : (
                          d.sizes.map((s) => (
                            <span
                              key={sizeKey(s.variant_id)}
                              className="recipe-sub"
                              data-tone={s.missing_costs.length ? "warn" : undefined}
                            >
                              {s.name ? `${s.name}: ` : ""}
                              {sizeCostText(s, d.currency_code)}
                              {s.own_recipe ? " · own recipe" : ""}
                            </span>
                          ))
                        )}
                      </td>
                      <td>
                        <div style={{ display: "flex", gap: "0.35rem" }}>
                          <AdminAction
                            type="button"
                            className="btn btn-ghost"
                            disabled={busy}
                            onClick={() => void openDish(d.menu_item_id)}
                            icon={d.has_recipe ? "edit" : "plus"}
                            label={`${d.has_recipe ? "Edit" : "Add"} recipe · ${d.name}`}
                          />
                          {d.has_recipe ? (
                            <AdminAction
                              type="button"
                              className="btn btn-danger"
                              disabled={busy}
                              onClick={() => void remove(d)}
                              icon="trash"
                              label={`Delete recipe · ${d.name}`}
                            />
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                  {shown.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="muted">
                        No dish matches “{search}”.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      <AdminDrawer open={detail !== null} title={detail ? `Recipe · ${detail.name}` : "Recipe"} onClose={close} wide>
        {detail ? (
          <form onSubmit={save} noValidate>
            <fieldset className="prod-mode">
              <legend>How is it made?</legend>
              {(["piece", "pot"] as MakeMode[]).map((m) => (
                <label key={m} className={`prod-mode-option${mode === m ? " is-on" : ""}`}>
                  <input
                    type="radio"
                    name="make_mode"
                    value={m}
                    checked={mode === m}
                    disabled={busy}
                    onChange={() => setMode(m)}
                  />
                  <span>
                    <strong>{makeModeLabel(m)}</strong>
                    <span className="recipe-sub">
                      {m === "pot" ? "Cooked in a pot, served by the plate: biriyani, curry, rice" : "Made fresh each time: burger, juice, omelette"}
                    </span>
                  </span>
                </label>
              ))}
            </fieldset>

            <h3 className="prod-size-title">
              {hasSizes ? "Main recipe" : "Recipe for one plate"}
              {hasSizes ? (
                <span className="recipe-sub">
                  For a size with share × 1. Other sizes use it × their share, or their own recipe below.
                </span>
              ) : null}
            </h3>
            <RowsEditor
              label={hasSizes ? "Main recipe" : "Recipe"}
              rows={rows[MAIN] ?? []}
              stock={stock}
              info={info}
              currency={currency}
              busy={busy}
              onChange={(next) => setSizeRows(MAIN, next)}
            />
            {!hasSizes ? totalFor(mainSize, null) : null}

            {detail.sizes
              .filter((s) => s.variant_id !== null)
              .map((s) => {
                const vid = s.variant_id as string;
                return (
                  <div className="prod-size" key={vid}>
                    <h3 className="prod-size-title">
                      {s.name}
                      <span className="recipe-sub">
                        {formatCurrency(s.price ?? "0", currency)} · share {shareText(share(s))}
                      </span>
                    </h3>
                    <div className="prod-size-choice" role="radiogroup" aria-label={`${s.name}: recipe`}>
                      <label>
                        <input
                          type="radio"
                          name={`own-${vid}`}
                          checked={!own[vid]}
                          disabled={busy}
                          onChange={() => toggleOwn(vid, false)}
                        />{" "}
                        Main recipe {shareText(share(s))}
                      </label>
                      <label>
                        <input
                          type="radio"
                          name={`own-${vid}`}
                          checked={!!own[vid]}
                          disabled={busy}
                          onChange={() => toggleOwn(vid, true)}
                        />{" "}
                        Its own recipe
                      </label>
                    </div>
                    {own[vid] ? (
                      <RowsEditor
                        label={s.name}
                        rows={rows[vid] ?? []}
                        stock={stock}
                        info={info}
                        currency={currency}
                        busy={busy}
                        onChange={(next) => setSizeRows(vid, next)}
                      />
                    ) : null}
                    {totalFor(s, vid)}
                  </div>
                );
              })}

            <div className="field prod-extra">
              <label htmlFor="prod-extra">Other cost per plate (optional)</label>
              <input
                id="prod-extra"
                value={extra}
                onChange={(e) => setExtra(e.target.value)}
                inputMode="decimal"
                placeholder="0"
                disabled={busy}
                aria-describedby="prod-extra-hint"
              />
              <span id="prod-extra-hint" className="recipe-sub">
                House masala or anything you don&apos;t list as an ingredient. Sizes take it × their share.
              </span>
            </div>

            {formError ? (
              <div className="error" role="alert">
                {formError}
              </div>
            ) : null}
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <AdminAction className="btn btn-primary" type="submit" disabled={busy} icon="save" label="Save recipe" showLabel />
              <AdminAction type="button" className="btn btn-ghost" disabled={busy} onClick={close} icon="close" label="Cancel" showLabel />
            </div>
          </form>
        ) : null}
      </AdminDrawer>
    </>
  );
}

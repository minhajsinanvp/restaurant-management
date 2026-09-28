"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminShell } from "@/components/admin/AdminShell";
import { api, apiEnvelope, ApiError } from "@/lib/admin/api";
import type { StockItem } from "@/lib/admin/types";
import { useAdminSession } from "@/lib/admin/useAdminSession";

const CATEGORIES = [
  { value: "expired", label: "Expired" },
  { value: "spoiled", label: "Spoiled" },
  { value: "prep", label: "Prep" },
  { value: "plate", label: "Plate" },
  { value: "other", label: "Other" },
];

type WasteEntry = {
  id: string;
  stock_item: string;
  stock_item_name: string;
  stock_item_sku: string;
  stock_item_unit: string;
  qty: string;
  category: string;
  notes: string;
  estimated_cost: string;
  currency_code: string;
  created_at: string;
};

type WasteMeta = {
  count?: number;
  total_cost?: string;
  currency_code?: string;
  by_category?: Record<string, string>;
};

function todayLocal() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatWhen(iso: string) {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function WastePage() {
  const router = useRouter();
  const session = useAdminSession();
  const [items, setItems] = useState<StockItem[]>([]);
  const [rows, setRows] = useState<WasteEntry[]>([]);
  const [meta, setMeta] = useState<WasteMeta>({});
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [day, setDay] = useState(todayLocal());
  const [filterCat, setFilterCat] = useState("");

  const [stockId, setStockId] = useState("");
  const [qty, setQty] = useState("");
  const [category, setCategory] = useState("spoiled");
  const [notes, setNotes] = useState("");

  const selected = useMemo(
    () => items.find((i) => i.id === stockId) ?? null,
    [items, stockId],
  );

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ from: day, to: day, limit: "200" });
      if (filterCat) qs.set("category", filterCat);

      const [stock, waste] = await Promise.all([
        api<StockItem[]>("/inventory/items/"),
        apiEnvelope<WasteEntry[]>(`/inventory/waste/?${qs}`),
      ]);

      setItems(stock);
      setStockId((prev) => prev || stock[0]?.id || "");
      setRows(waste.data);
      setMeta({
        count: waste.meta.count as number | undefined,
        total_cost: waste.meta.total_cost as string | undefined,
        currency_code: waste.meta.currency_code as string | undefined,
        by_category: waste.meta.by_category as Record<string, string> | undefined,
      });
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [day, filterCat, router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  async function onLog(e: FormEvent) {
    e.preventDefault();
    if (!stockId) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const raw = Number(qty);
      if (!Number.isFinite(raw) || raw <= 0) {
        throw new ApiError(400, "validation_error", "Qty must be > 0");
      }
      await api("/inventory/waste/", {
        method: "POST",
        body: {
          stock_item_id: stockId,
          qty: String(raw),
          category,
          notes: notes.trim(),
        },
      });
      setQty("");
      setNotes("");
      setFormOpen(false);
      setNote("Waste logged");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Log failed");
    } finally {
      setBusy(false);
    }
  }

  function openAdd() {
    setFormOpen(true);
  }

  function closeForm() {
    setFormOpen(false);
  }

  const currency = meta.currency_code || selected?.currency_code || "INR";

  return (
    <AdminShell>

      <p className="muted">
        Log expired / spoiled / prep / plate waste · stock drops · cost from unit cost.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      <section className="panel">
          <div className="admin-panel-head">
            <h2>Day</h2>
            <AdminAction
                type="button"
                className="btn btn-primary"
                icon="plus"
                label="Add waste"
                showLabel
                disabled={busy}
                onClick={openAdd}
              />
          </div>
          <div className="admin-filter-bar">
            <label className="admin-date-control">
              <AdminIcon name="calendar" />
              <input
                type="date"
                value={day}
                onChange={(e) => setDay(e.target.value)}
                disabled={busy}
                aria-label="Waste day"
              />
            </label>
            <select
              value={filterCat}
              onChange={(e) => setFilterCat(e.target.value)}
              disabled={busy}
              aria-label="Waste category"
            >
              <option value="">All categories</option>
              {CATEGORIES.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>

          <p className="muted" style={{ marginTop: 0 }}>
            Total cost:{" "}
            <strong>
              {currency} {meta.total_cost ?? "0.00"}
            </strong>
            {meta.count != null ? ` · ${meta.count} entries` : ""}
          </p>
          {meta.by_category && Object.keys(meta.by_category).length > 0 ? (
            <p className="muted" style={{ marginTop: "-0.35rem" }}>
              {Object.entries(meta.by_category)
                .map(([k, v]) => `${k}: ${currency} ${v}`)
                .join(" · ")}
            </p>
          ) : null}

          {rows.length === 0 ? (
            <AdminEmptyState
              icon="trash"
              title="No waste logged"
              description="Log spoilage or prep waste for this day to track cost."
              actionLabel="Add waste"
              onAction={openAdd}
            />
          ) : (
            <ul className="lines">
              {rows.map((r) => (
                <li key={r.id}>
                  <span>
                    <strong>{r.stock_item_name}</strong>
                    <span className="muted">
                      {" "}
                      · {r.qty} {r.stock_item_unit} · {r.category || "—"} ·{" "}
                      {r.currency_code} {r.estimated_cost}
                      {r.notes ? ` · ${r.notes}` : ""} · {formatWhen(r.created_at)}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

      <AdminDrawer open={formOpen} title="Add waste" onClose={closeForm}>
          <form id="admin-add-waste" onSubmit={onLog}>
            <div className="field">
              <label htmlFor="stock">Stock item</label>
              <select
                id="stock"
                value={stockId}
                onChange={(e) => setStockId(e.target.value)}
                disabled={busy}
                required
                autoFocus
              >
                {items.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.name} · {i.qty_on_hand} {i.unit} on hand
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="wqty">Qty wasted</label>
              <input
                id="wqty"
                inputMode="decimal"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                placeholder={selected ? selected.unit : "qty"}
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="wcat">Category</label>
              <select
                id="wcat"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                disabled={busy}
              >
                {CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="wnotes">Notes (optional)</label>
              <input
                id="wnotes"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Fridge fail / trim…"
                disabled={busy}
              />
            </div>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <AdminAction
                type="submit"
                className="btn btn-primary"
                disabled={busy || !stockId}
                icon="trash"
                label="Add waste"
                showLabel
              />
              <AdminAction
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={closeForm}
                icon="close"
                label="Cancel"
                showLabel
              />
            </div>
          </form>
      </AdminDrawer>

    </AdminShell>
  );
}

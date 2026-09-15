"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminShell } from "@/components/AdminShell";
import { api, ApiError } from "@/lib/api";
import type { StockItem } from "@/lib/types";
import { useAdminSession } from "@/lib/useAdminSession";

type ReceiveLineDraft = {
  key: string;
  stock_item_id: string;
  qty: string;
  unit_cost: string;
};

type ReceiveRow = {
  id: string;
  number: string;
  supplier_id: string | null;
  supplier_code: string | null;
  supplier_name: string;
  reference: string;
  notes: string;
  received_at: string;
  line_count: number;
  estimated_total: string;
  branch_name: string;
  lines: {
    id: string;
    stock_item_name: string;
    stock_item_sku: string;
    stock_item_unit: string;
    qty: string;
    unit_cost: string | null;
  }[];
};

type SupplierOpt = {
  id: string;
  name: string;
  code: string;
};

function newLine(stockId = ""): ReceiveLineDraft {
  return {
    key: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    stock_item_id: stockId,
    qty: "",
    unit_cost: "",
  };
}

function formatWhen(iso: string) {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function ReceivePage() {
  const router = useRouter();
  const session = useAdminSession();
  const [items, setItems] = useState<StockItem[]>([]);
  const [suppliers, setSuppliers] = useState<SupplierOpt[]>([]);
  const [rows, setRows] = useState<ReceiveRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [supplierId, setSupplierId] = useState("");
  const [supplier, setSupplier] = useState("");
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<ReceiveLineDraft[]>([newLine()]);

  const load = useCallback(async () => {
    try {
      const [stock, vendorList, receives] = await Promise.all([
        api<StockItem[]>("/inventory/items/"),
        api<SupplierOpt[]>("/inventory/suppliers/?active=1"),
        api<ReceiveRow[]>("/inventory/receives/?limit=50"),
      ]);
      setItems(stock);
      setSuppliers(vendorList);
      setRows(receives);
      setLines((prev) => {
        if (prev.length === 1 && !prev[0].stock_item_id && stock[0]) {
          return [{ ...prev[0], stock_item_id: stock[0].id }];
        }
        return prev;
      });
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

  function updateLine(key: string, patch: Partial<ReceiveLineDraft>) {
    setLines((prev) =>
      prev.map((line) => (line.key === key ? { ...line, ...patch } : line)),
    );
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const payloadLines = lines
        .filter((l) => l.stock_item_id && l.qty)
        .map((l) => {
          const row: {
            stock_item_id: string;
            qty: string;
            unit_cost?: string | null;
          } = {
            stock_item_id: l.stock_item_id,
            qty: l.qty,
          };
          if (l.unit_cost.trim() !== "") {
            row.unit_cost = l.unit_cost;
          }
          return row;
        });
      if (payloadLines.length === 0) {
        setError("Add at least one line with qty");
        return;
      }
      const created = await api<ReceiveRow>("/inventory/receives/", {
        method: "POST",
        body: {
          supplier_id: supplierId || null,
          supplier_name: supplier.trim(),
          reference: reference.trim(),
          notes: notes.trim(),
          lines: payloadLines,
        },
      });
      setNote(`Posted ${created.number} · ${created.line_count} line(s)`);
      setSupplierId("");
      setSupplier("");
      setReference("");
      setNotes("");
      setLines([newLine(items[0]?.id || "")]);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Receive failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>
      <h1>Stock receive</h1>
      <p className="muted">
        Log vendor delivery for the working branch. Updates on-hand qty and optional
        unit cost. Prefer this over single-line Inventory adjust for purchases.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>New delivery</h2>
        <form onSubmit={onSubmit}>
          <div className="grid-2">
            <div className="field">
              <label htmlFor="supplier-pick">Supplier (master)</label>
              <select
                id="supplier-pick"
                value={supplierId}
                onChange={(e) => {
                  const id = e.target.value;
                  setSupplierId(id);
                  const hit = suppliers.find((s) => s.id === id);
                  if (hit) setSupplier(hit.name);
                }}
                disabled={busy}
              >
                <option value="">— Free text / none —</option>
                {suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.code})
                  </option>
                ))}
              </select>
              <p className="muted" style={{ margin: "0.35rem 0 0", fontSize: "0.85rem" }}>
                Manage list on{" "}
                <a href="/suppliers">Suppliers</a>.
              </p>
            </div>
            <div className="field">
              <label htmlFor="supplier">Name snapshot / free text</label>
              <input
                id="supplier"
                value={supplier}
                onChange={(e) => setSupplier(e.target.value)}
                placeholder="Metro Cash & Carry"
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="reference">Invoice / challan</label>
              <input
                id="reference"
                value={reference}
                onChange={(e) => setReference(e.target.value)}
                placeholder="INV-1042"
                disabled={busy}
              />
            </div>
          </div>
          <div className="field">
            <label htmlFor="notes">Notes</label>
            <input
              id="notes"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              disabled={busy}
            />
          </div>

          <h3 style={{ marginTop: "1rem" }}>Lines</h3>
          {lines.map((line, idx) => (
            <div
              key={line.key}
              style={{
                display: "grid",
                gridTemplateColumns: "2fr 1fr 1fr auto",
                gap: "0.5rem",
                alignItems: "end",
                marginBottom: "0.5rem",
              }}
            >
              <div className="field" style={{ marginBottom: 0 }}>
                {idx === 0 ? <label>Item</label> : null}
                <select
                  value={line.stock_item_id}
                  disabled={busy || items.length === 0}
                  onChange={(e) =>
                    updateLine(line.key, { stock_item_id: e.target.value })
                  }
                  required
                >
                  {items.length === 0 ? (
                    <option value="">No stock items</option>
                  ) : (
                    items.map((i) => (
                      <option key={i.id} value={i.id}>
                        {i.name} ({i.sku}) · {i.qty_on_hand} {i.unit}
                      </option>
                    ))
                  )}
                </select>
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                {idx === 0 ? <label>Qty</label> : null}
                <input
                  type="number"
                  step="0.001"
                  min="0.001"
                  value={line.qty}
                  onChange={(e) => updateLine(line.key, { qty: e.target.value })}
                  required
                  disabled={busy}
                />
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                {idx === 0 ? <label>Unit cost</label> : null}
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={line.unit_cost}
                  onChange={(e) =>
                    updateLine(line.key, { unit_cost: e.target.value })
                  }
                  placeholder="optional"
                  disabled={busy}
                />
              </div>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={busy || lines.length <= 1}
                onClick={() =>
                  setLines((prev) => prev.filter((l) => l.key !== line.key))
                }
              >
                Remove
              </button>
            </div>
          ))}
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy || items.length === 0}
              onClick={() =>
                setLines((prev) => [...prev, newLine(items[0]?.id || "")])
              }
            >
              Add line
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || items.length === 0}
            >
              Post receive
            </button>
          </div>
        </form>
      </section>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>Recent receives</h2>
        {rows.length === 0 ? (
          <p className="muted">No receives yet for this branch.</p>
        ) : (
          <ul className="lines">
            {rows.map((r) => (
              <li key={r.id} style={{ flexDirection: "column", alignItems: "stretch" }}>
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    gap: "0.5rem",
                    flexWrap: "wrap",
                  }}
                >
                  <span>
                    <strong>{r.number}</strong>
                    <span className="muted">
                      {" "}
                      · {formatWhen(r.received_at)}
                      {r.supplier_name ? ` · ${r.supplier_name}` : ""}
                      {r.reference ? ` · ${r.reference}` : ""}
                      {` · ${r.line_count} line(s)`}
                      {r.estimated_total !== "0.00"
                        ? ` · ₹${r.estimated_total}`
                        : ""}
                    </span>
                  </span>
                </div>
                <ul style={{ margin: "0.35rem 0 0", paddingLeft: "1.1rem" }}>
                  {r.lines.map((l) => (
                    <li key={l.id} className="muted">
                      {l.stock_item_name}: +{l.qty} {l.stock_item_unit}
                      {l.unit_cost != null ? ` @ ${l.unit_cost}` : ""}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        )}
      </section>
    </AdminShell>
  );
}

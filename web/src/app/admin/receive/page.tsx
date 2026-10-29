"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { api, ApiError } from "@/lib/admin/api";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import type { StockItem } from "@/lib/admin/types";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { formatDateTime } from "@/lib/datetime";
import { formatCurrency } from "@/lib/money";
import { tenantCurrency } from "@/lib/tenantLocale";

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
  purchase_order_id: string | null;
  purchase_order_number: string | null;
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

type PoLine = {
  id: string;
  stock_item_id: string;
  stock_item_name: string;
  stock_item_sku: string;
  stock_item_unit: string;
  qty_ordered: string;
  qty_received: string;
  qty_remaining: string;
  unit_cost: string | null;
};

type OpenPo = {
  id: string;
  number: string;
  status: string;
  supplier_id: string;
  supplier_name: string;
  supplier_code: string;
  lines: PoLine[];
};

function newLine(item?: StockItem | null): ReceiveLineDraft {
  return {
    key: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    stock_item_id: item?.id || "",
    qty: "",
    unit_cost: item?.cost_per_unit ?? "",
  };
}

export default function ReceivePage() {
  const router = useRouter();
  const session = useAdminSession();
  const [items, setItems] = useState<StockItem[]>([]);
  const [suppliers, setSuppliers] = useState<SupplierOpt[]>([]);
  const [openPos, setOpenPos] = useState<OpenPo[]>([]);
  const [rows, setRows] = useState<ReceiveRow[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [detail, setDetail] = useState<ReceiveRow | null>(null);

  const [purchaseOrderId, setPurchaseOrderId] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [supplier, setSupplier] = useState("");
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<ReceiveLineDraft[]>([newLine()]);

  const selectedPo = openPos.find((p) => p.id === purchaseOrderId) ?? null;

  const load = useCallback(async () => {
    try {
      const [stock, vendorList, pos, receives] = await Promise.all([
        api<StockItem[]>("/inventory/items/", { remember: true }),
        api<SupplierOpt[]>("/inventory/suppliers/?active=1", { remember: true }),
        api<OpenPo[]>("/inventory/purchase-orders/?status=ordered,partial&limit=50", { remember: true }),
        api<ReceiveRow[]>("/inventory/receives/?limit=50", { remember: true }),
      ]);
      setItems(stock);
      setSuppliers(vendorList);
      setOpenPos(pos);
      setRows(receives);
      setLines((prev) => {
        if (prev.length === 1 && !prev[0].stock_item_id && stock[0]) {
          return [newLine(stock[0])];
        }
        return prev;
      });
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

  useRememberedRefresh(load);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  function applyPo(poId: string) {
    setPurchaseOrderId(poId);
    if (!poId) return;
    const po = openPos.find((p) => p.id === poId);
    if (!po) return;
    setSupplierId(po.supplier_id);
    setSupplier(po.supplier_name);
    const remaining = po.lines.filter(
      (l) => parseFloat(l.qty_remaining) > 0,
    );
    if (remaining.length === 0) {
      setLines([newLine(items[0] || null)]);
      return;
    }
    setLines(
      remaining.map((l) => ({
        key: `${l.id}-${Date.now()}`,
        stock_item_id: l.stock_item_id,
        qty: l.qty_remaining,
        unit_cost: l.unit_cost ?? "",
      })),
    );
  }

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
          purchase_order_id: purchaseOrderId || null,
          supplier_id: supplierId || null,
          supplier_name: supplier.trim(),
          reference: reference.trim(),
          notes: notes.trim(),
          lines: payloadLines,
        },
      });
      setNote(
        `Posted ${created.number}` +
        (created.purchase_order_number
          ? ` against ${created.purchase_order_number}`
          : "") +
        ` · ${created.line_count} line(s)`,
      );
      setPurchaseOrderId("");
      setSupplierId("");
      setSupplier("");
      setReference("");
      setNotes("");
      setLines([newLine(items[0] || null)]);
      setFormOpen(false);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Receive failed");
    } finally {
      setBusy(false);
    }
  }

  function openAdd() {
    setDetail(null);
    setFormOpen(true);
  }

  function closeForm() {
    setFormOpen(false);
  }

  async function openDetail(row: ReceiveRow) {
    setFormOpen(false);
    setDetail(row);
    try {
      const fresh = await api<ReceiveRow>(`/inventory/receives/${row.id}/`);
      setDetail(fresh);
    } catch {
      /* keep list snapshot */
    }
  }

  function closeDetail() {
    setDetail(null);
  }

  const lineItemOptions = selectedPo
    ? selectedPo.lines.map((l) => ({
      id: l.stock_item_id,
      label: `${l.stock_item_name} (${l.stock_item_sku}) · left ${l.qty_remaining} ${l.stock_item_unit}`,
      unit: l.stock_item_unit,
      unit_cost: l.unit_cost,
    }))
    : items.map((i) => ({
      id: i.id,
      label: `${i.name} (${i.sku}) · ${i.qty_on_hand} ${i.unit}`,
      unit: i.unit,
      unit_cost: i.cost_per_unit,
    }));

  return (
    <>

      <p className="muted">
        Log vendor delivery for the working branch. Optional: pick an open PO to
        auto-fill lines (partial OK). Manage POs on{" "}
        <a href="/admin/purchase-orders">Purchase orders</a>.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      <AdminDrawer open={formOpen} title="Add receive" onClose={closeForm} wide>
        <form onSubmit={onSubmit}>
          <div className="grid-2">
            <div className="field">
              <label htmlFor="po-pick">Against PO (optional)</label>
              <select
                id="po-pick"
                value={purchaseOrderId}
                onChange={(e) => applyPo(e.target.value)}
                disabled={busy}
              >
                <option value="">— Ad-hoc receive —</option>
                {openPos.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.number} · {p.supplier_name} ({p.status})
                  </option>
                ))}
              </select>
            </div>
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
                disabled={busy || Boolean(purchaseOrderId)}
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
                <a href="/admin/suppliers">Suppliers</a>.
              </p>
            </div>
            <div className="field">
              <label htmlFor="supplier">Name snapshot / free text</label>
              <input
                id="supplier"
                value={supplier}
                onChange={(e) => setSupplier(e.target.value)}
                placeholder="Metro Cash & Carry"
                disabled={busy || Boolean(purchaseOrderId)}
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
          {lines.map((line, idx) => {
            const selected = lineItemOptions.find((i) => i.id === line.stock_item_id);
            return (
            <div
              key={line.key}
              style={{
                display: "grid",
                gridTemplateColumns: "2fr 0.7fr 1fr 1fr auto",
                gap: "0.5rem",
                alignItems: "end",
                marginBottom: "0.5rem",
              }}
            >
              <div className="field" style={{ marginBottom: 0 }}>
                {idx === 0 ? <label htmlFor={`rcv-${line.key}-item`}>Item</label> : null}
                <select
                  id={`rcv-${line.key}-item`}
                  aria-label={idx === 0 ? undefined : `Item, line ${idx + 1}`}
                  value={line.stock_item_id}
                  disabled={busy || lineItemOptions.length === 0}
                  onChange={(e) => {
                    const id = e.target.value;
                    const hit = lineItemOptions.find((i) => i.id === id);
                    updateLine(line.key, {
                      stock_item_id: id,
                      unit_cost: hit?.unit_cost ?? "",
                    });
                  }}
                  required
                >
                  {lineItemOptions.length === 0 ? (
                    <option value="">No stock items</option>
                  ) : (
                    lineItemOptions.map((i) => (
                      <option key={i.id} value={i.id}>
                        {i.label}
                      </option>
                    ))
                  )}
                </select>
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                {idx === 0 ? <label htmlFor={`rcv-${line.key}-unit`}>Unit</label> : null}
                <input
                  id={`rcv-${line.key}-unit`}
                  value={selected?.unit || ""}
                  readOnly
                  disabled
                  aria-label={idx === 0 ? undefined : `Unit, line ${idx + 1}`}
                  title="Unit (from stock item)"
                />
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                {idx === 0 ? <label htmlFor={`rcv-${line.key}-qty`}>Qty</label> : null}
                <input
                  id={`rcv-${line.key}-qty`}
                  aria-label={idx === 0 ? undefined : `Qty, line ${idx + 1}`}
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
                {idx === 0 ? <label htmlFor={`rcv-${line.key}-cost`}>Unit cost</label> : null}
                <input
                  id={`rcv-${line.key}-cost`}
                  aria-label={idx === 0 ? undefined : `Unit cost, line ${idx + 1}`}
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
              <AdminAction
                type="button"
                className="btn btn-ghost"
                disabled={busy || lines.length <= 1}
                onClick={() =>
                  setLines((prev) => prev.filter((l) => l.key !== line.key))
                }
                icon="trash"
                label="Remove"
              />
            </div>
            );
          })}
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction
              type="button"
              className="btn btn-secondary"
              disabled={busy || lineItemOptions.length === 0}
              onClick={() => {
                const first = lineItemOptions[0];
                const stock = items.find((i) => i.id === first?.id) || null;
                setLines((prev) => [
                  ...prev,
                  {
                    ...newLine(stock),
                    stock_item_id: first?.id || "",
                    unit_cost: first?.unit_cost ?? stock?.cost_per_unit ?? "",
                  },
                ]);
              }}
              icon="plus"
              label="Add line"
              showLabel
            />
            <AdminAction
              type="submit"
              className="btn btn-primary"
              disabled={busy || lineItemOptions.length === 0}
              icon="receive"
              label="Add receive"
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

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div className="admin-panel-head">
          <h2>Recent receives</h2>
          <AdminAction
              type="button"
              className="btn btn-primary"
              icon="plus"
              label="Add receive"
              showLabel
              disabled={busy}
              onClick={openAdd}
            />
        </div>
        {!loaded ? (
          <AdminListSkeleton />
        ) : rows.length === 0 ? (
          <AdminEmptyState
            icon="receive"
            title="No receives yet"
            description="Add a receive to put stock on this branch."
            actionLabel="Add receive"
            onAction={openAdd}
          />
        ) : (
          <div className="admin-card-grid admin-doc-card-grid" role="list" aria-label="Recent receives">
            {rows.map((r) => (
              <article
                key={r.id}
                className={`admin-entity-card admin-doc-card is-clickable${detail?.id === r.id ? " is-selected" : ""}`}
                data-status="active"
                role="button"
                tabIndex={0}
                aria-label={`Open ${r.number}`}
                onClick={() => void openDetail(r)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    void openDetail(r);
                  }
                }}
              >
                <div className="admin-entity-card-top">
                  <span className="admin-entity-card-icon" aria-hidden="true">
                    <AdminIcon name="receive" />
                  </span>
                  <span className="admin-status" data-status="active">
                    {r.line_count} line{r.line_count === 1 ? "" : "s"}
                  </span>
                </div>
                <div className="admin-entity-card-body">
                  <strong className="admin-entity-card-title">{r.number}</strong>
                  <span className="admin-entity-card-subtitle">
                    {r.supplier_name || "No supplier"}
                  </span>
                  <span className="admin-entity-card-meta">
                    {formatDateTime(r.received_at)}
                    {r.purchase_order_number ? ` · ${r.purchase_order_number}` : ""}
                    {r.reference ? ` · ${r.reference}` : ""}
                  </span>
                  {r.estimated_total !== "0.00" ? (
                    <span className="admin-entity-card-meta">
                      {formatCurrency(r.estimated_total, tenantCurrency())}
                    </span>
                  ) : null}
                  <ul className="admin-doc-card-lines">
                    {r.lines.slice(0, 3).map((l) => (
                      <li key={l.id}>
                        {l.stock_item_name}: +{l.qty} {l.stock_item_unit}
                        {l.unit_cost != null ? ` @ ${l.unit_cost}` : ""}
                      </li>
                    ))}
                    {r.lines.length > 3 ? <li>+{r.lines.length - 3} more</li> : null}
                  </ul>
                </div>
                <div className="admin-entity-card-actions">
                  <span className="admin-entity-card-note">View details</span>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <AdminDrawer
        open={Boolean(detail)}
        title={detail ? detail.number : "Receive"}
        onClose={closeDetail}
        wide
      >
        {detail ? (
          <div className="admin-detail-block">
            <div className="admin-detail-status">
              <span className="admin-status" data-status="active">Received</span>
              <span className="muted">
                {detail.line_count} line{detail.line_count === 1 ? "" : "s"}
              </span>
            </div>
            <div className="admin-detail-grid">
              <div className="admin-detail-field">
                <span>Supplier</span>
                <strong>{detail.supplier_name || "—"}</strong>
              </div>
              <div className="admin-detail-field">
                <span>Branch</span>
                <strong>{detail.branch_name || "—"}</strong>
              </div>
              <div className="admin-detail-field">
                <span>Received</span>
                <strong>{formatDateTime(detail.received_at)}</strong>
              </div>
              <div className="admin-detail-field">
                <span>Purchase order</span>
                <strong>{detail.purchase_order_number || "—"}</strong>
              </div>
              <div className="admin-detail-field">
                <span>Reference</span>
                <strong>{detail.reference || "—"}</strong>
              </div>
              <div className="admin-detail-field">
                <span>Estimated total</span>
                <strong>
                  {detail.estimated_total !== "0.00"
                    ? formatCurrency(detail.estimated_total, tenantCurrency())
                    : "—"}
                </strong>
              </div>
              {detail.notes ? (
                <div className="admin-detail-field admin-detail-field--full">
                  <span>Notes</span>
                  <strong>{detail.notes}</strong>
                </div>
              ) : null}
            </div>
            <div>
              <h3 style={{ margin: "0 0 0.55rem", fontSize: "0.92rem" }}>Lines</h3>
              <ul className="admin-detail-lines">
                {detail.lines.map((l) => (
                  <li key={l.id}>
                    <span>
                      <strong>{l.stock_item_name}</strong>
                      <span className="muted">
                        {l.stock_item_sku} · +{l.qty} {l.stock_item_unit}
                      </span>
                    </span>
                    <strong>{l.unit_cost != null ? formatCurrency(l.unit_cost, tenantCurrency()) : "—"}</strong>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        ) : null}
      </AdminDrawer>
    </>
  );
}

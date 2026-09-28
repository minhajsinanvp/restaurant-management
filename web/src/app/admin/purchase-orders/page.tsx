"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminShell } from "@/components/admin/AdminShell";
import { AdminTabs } from "@/components/admin/AdminTabs";
import { api, ApiError } from "@/lib/admin/api";
import type { StockItem } from "@/lib/admin/types";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type SupplierOpt = { id: string; name: string; code: string };

type LineDraft = {
  key: string;
  stock_item_id: string;
  qty_ordered: string;
  unit_cost: string;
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

type PurchaseOrder = {
  id: string;
  number: string;
  status: string;
  supplier_id: string;
  supplier_name: string;
  supplier_code: string;
  expected_at: string | null;
  notes: string;
  reference: string;
  ordered_at: string | null;
  line_count: number;
  lines: PoLine[];
  created_at: string;
};

function suggestReorderQty(item: StockItem) {
  const onHand = Number.parseFloat(item.qty_on_hand) || 0;
  const reorder = Number.parseFloat(item.reorder_level) || 0;
  const deficit = reorder - onHand;
  if (deficit > 0) return String(deficit);
  return "";
}

function defaultsForItem(item: StockItem | undefined): Pick<LineDraft, "qty_ordered" | "unit_cost"> {
  if (!item) return { qty_ordered: "", unit_cost: "" };
  return {
    qty_ordered: suggestReorderQty(item),
    unit_cost: item.cost_per_unit ?? "",
  };
}

function newLine(item?: StockItem | null): LineDraft {
  const defaults = defaultsForItem(item || undefined);
  return {
    key: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    stock_item_id: item?.id || "",
    qty_ordered: defaults.qty_ordered,
    unit_cost: defaults.unit_cost,
  };
}

function formatWhen(iso: string | null) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

function poStatusTone(status: string) {
  if (status === "cancelled") return "off";
  if (status === "received") return "active";
  if (status === "partial" || status === "ordered") return "occupied";
  return "reserved";
}

export default function PurchaseOrdersPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [items, setItems] = useState<StockItem[]>([]);
  const [suppliers, setSuppliers] = useState<SupplierOpt[]>([]);
  const [rows, setRows] = useState<PurchaseOrder[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);

  const [supplierId, setSupplierId] = useState("");
  const [expectedAt, setExpectedAt] = useState("");
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<LineDraft[]>([newLine()]);

  const itemsById = useMemo(() => {
    const map = new Map<string, StockItem>();
    for (const item of items) map.set(item.id, item);
    return map;
  }, [items]);

  const openRows = useMemo(
    () => rows.filter((r) => r.status === "ordered" || r.status === "partial"),
    [rows],
  );

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ limit: "50" });
      if (statusFilter) qs.set("status", statusFilter);
      const [stock, vendorList, pos] = await Promise.all([
        api<StockItem[]>("/inventory/items/"),
        api<SupplierOpt[]>("/inventory/suppliers/?active=1"),
        api<PurchaseOrder[]>(`/inventory/purchase-orders/?${qs}`),
      ]);
      setItems(stock);
      setSuppliers(vendorList);
      setRows(pos);
      setSupplierId((prev) => prev || vendorList[0]?.id || "");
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
  }, [router, statusFilter]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  function updateLine(key: string, patch: Partial<LineDraft>) {
    setLines((prev) =>
      prev.map((line) => (line.key === key ? { ...line, ...patch } : line)),
    );
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    if (!supplierId) {
      setError("Pick a supplier");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const payloadLines = lines
        .filter((l) => l.stock_item_id && l.qty_ordered)
        .map((l) => {
          const row: {
            stock_item_id: string;
            qty_ordered: string;
            unit_cost?: string | null;
          } = {
            stock_item_id: l.stock_item_id,
            qty_ordered: l.qty_ordered,
          };
          if (l.unit_cost.trim() !== "") row.unit_cost = l.unit_cost;
          return row;
        });
      if (payloadLines.length === 0) {
        setError("Add at least one line");
        return;
      }
      const created = await api<PurchaseOrder>("/inventory/purchase-orders/", {
        method: "POST",
        body: {
          supplier_id: supplierId,
          expected_at: expectedAt || null,
          reference: reference.trim(),
          notes: notes.trim(),
          lines: payloadLines,
        },
      });
      setNote(`Created ${created.number} (draft)`);
      setExpectedAt("");
      setReference("");
      setNotes("");
      setLines([newLine(items[0] || null)]);
      setFormOpen(false);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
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

  async function markOrdered(id: string) {
    setBusy(true);
    setError(null);
    try {
      const po = await api<PurchaseOrder>(
        `/inventory/purchase-orders/${id}/order/`,
        { method: "POST", body: {} },
      );
      setNote(`${po.number} marked ordered`);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Order failed");
    } finally {
      setBusy(false);
    }
  }

  async function cancelPo(id: string) {
    if (!window.confirm("Cancel this PO?")) return;
    setBusy(true);
    try {
      const po = await api<PurchaseOrder>(
        `/inventory/purchase-orders/${id}/cancel/`,
        { method: "POST", body: {} },
      );
      setNote(`${po.number} cancelled`);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Cancel failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>

      <p className="muted">
        Draft → mark ordered → receive against the PO on{" "}
        <a href="/admin/receive">Receive</a>. Partial deliveries supported.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      {openRows.length > 0 ? (
        <p className="muted" style={{ marginTop: "0.5rem" }}>
          Open for receive: {openRows.map((p) => p.number).join(", ")}
        </p>
      ) : null}

      <AdminDrawer open={formOpen} title="Add purchase order" onClose={closeForm} wide>
        <form onSubmit={onCreate}>
          <div className="grid-2">
            <div className="field">
              <label htmlFor="supplier">Supplier</label>
              <select
                id="supplier"
                value={supplierId}
                onChange={(e) => setSupplierId(e.target.value)}
                disabled={busy || suppliers.length === 0}
                required
              >
                {suppliers.length === 0 ? (
                  <option value="">Add suppliers first</option>
                ) : null}
                {suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.code})
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="expected">Expected date</label>
              <div className="admin-date-control">
                <AdminIcon name="calendar" />
                <input
                  id="expected"
                  type="date"
                  value={expectedAt}
                  onChange={(e) => setExpectedAt(e.target.value)}
                  disabled={busy}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="ref">Reference / quote #</label>
              <input
                id="ref"
                value={reference}
                onChange={(e) => setReference(e.target.value)}
                disabled={busy}
              />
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
          </div>

          <h3 style={{ marginTop: "1rem" }}>Lines</h3>
          {lines.map((line) => {
            const selected = itemsById.get(line.stock_item_id);
            return (
            <div
              key={line.key}
              className="grid-2"
              style={{ marginBottom: "0.5rem", alignItems: "end" }}
            >
              <div className="field">
                <label>Stock item</label>
                <select
                  value={line.stock_item_id}
                  onChange={(e) => {
                    const item = itemsById.get(e.target.value);
                    updateLine(line.key, {
                      stock_item_id: e.target.value,
                      ...defaultsForItem(item),
                    });
                  }}
                  disabled={busy}
                >
                  {items.map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.name} ({i.sku}) · {i.qty_on_hand}/{i.reorder_level} {i.unit}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>Unit</label>
                <input
                  value={selected?.unit || ""}
                  readOnly
                  disabled
                  aria-label="Unit (from stock item)"
                />
              </div>
              <div className="field">
                <label>Qty ordered</label>
                <input
                  value={line.qty_ordered}
                  onChange={(e) =>
                    updateLine(line.key, { qty_ordered: e.target.value })
                  }
                  inputMode="decimal"
                  placeholder={selected ? `e.g. to reach ${selected.reorder_level}` : undefined}
                  disabled={busy}
                  required
                />
              </div>
              <div className="field">
                <label>Unit cost</label>
                <input
                  value={line.unit_cost}
                  onChange={(e) =>
                    updateLine(line.key, { unit_cost: e.target.value })
                  }
                  inputMode="decimal"
                  placeholder={selected?.cost_per_unit ? undefined : "optional"}
                  disabled={busy}
                />
              </div>
              <div>
                {lines.length > 1 ? (
                  <AdminAction
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy}
                    onClick={() =>
                      setLines((prev) => prev.filter((l) => l.key !== line.key))
                    }
                    icon="trash"
                    label="Remove"
                  />
                ) : null}
              </div>
            </div>
            );
          })}
          <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.5rem" }}>
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={() => setLines((prev) => [...prev, newLine(items[0] || null)])}
              icon="plus"
              label="Add line"
              showLabel
            />
            <AdminAction
              type="submit"
              className="btn btn-primary"
              disabled={busy}
              icon="plus"
              label="Add draft"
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

      <section className="panel" style={{ marginTop: "1.25rem" }}>
        <div className="admin-panel-head">
          <h2>Orders</h2>
          <AdminAction
              type="button"
              className="btn btn-primary"
              icon="plus"
              label="Add purchase order"
              showLabel
              disabled={busy}
              onClick={openAdd}
            />
        </div>
        <AdminTabs
          label="Purchase order status"
          value={statusFilter || "all"}
          onChange={(id) => setStatusFilter(id === "all" ? "" : id)}
          tabs={[
            { id: "all", label: "All" },
            { id: "draft", label: "Draft" },
            { id: "ordered", label: "Ordered" },
            { id: "partial", label: "Partial" },
            { id: "received", label: "Received" },
            { id: "cancelled", label: "Cancelled" },
          ]}
        />
        {rows.length === 0 ? (
          <AdminEmptyState
            icon="calendar"
            title="No purchase orders yet"
            description="Add a draft PO, then order it and receive against it."
            actionLabel="Add purchase order"
            onAction={openAdd}
          />
        ) : (
          <div className="admin-card-grid admin-doc-card-grid" role="list" aria-label="Purchase orders" style={{ marginTop: "0.75rem" }}>
            {rows.map((po) => (
              <article
                key={po.id}
                className="admin-entity-card admin-doc-card"
                data-status={poStatusTone(po.status)}
                role="listitem"
              >
                <div className="admin-entity-card-top">
                  <span className="admin-entity-card-icon" aria-hidden="true">
                    <AdminIcon name="download" />
                  </span>
                  <span className="admin-status" data-status={poStatusTone(po.status)}>
                    {po.status}
                  </span>
                </div>
                <div className="admin-entity-card-body">
                  <strong className="admin-entity-card-title">{po.number}</strong>
                  <span className="admin-entity-card-subtitle">{po.supplier_name}</span>
                  <span className="admin-entity-card-meta">
                    {po.line_count} line{po.line_count === 1 ? "" : "s"}
                    {po.expected_at ? ` · due ${po.expected_at}` : ""}
                  </span>
                  <ul className="admin-doc-card-lines">
                    {po.lines.slice(0, 3).map((l) => (
                      <li key={l.id}>
                        {l.qty_ordered} {l.stock_item_unit} {l.stock_item_name}
                        <span> · left {l.qty_remaining}</span>
                      </li>
                    ))}
                    {po.lines.length > 3 ? (
                      <li>+{po.lines.length - 3} more</li>
                    ) : null}
                  </ul>
                  <span className="admin-entity-card-meta">
                    Created {formatWhen(po.created_at)}
                    {po.ordered_at ? ` · ordered ${formatWhen(po.ordered_at)}` : ""}
                  </span>
                </div>
                {(po.status === "draft" || po.status === "ordered") ? (
                  <div className="admin-entity-card-actions">
                    {po.status === "draft" ? (
                      <AdminAction
                        type="button"
                        className="btn btn-secondary"
                        disabled={busy}
                        onClick={() => void markOrdered(po.id)}
                        icon="check"
                        label="Mark ordered"
                        showLabel
                      />
                    ) : null}
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => void cancelPo(po.id)}
                      icon="close"
                      label="Cancel"
                      showLabel
                    />
                  </div>
                ) : null}
              </article>
            ))}
          </div>
        )}
      </section>
    </AdminShell>
  );
}

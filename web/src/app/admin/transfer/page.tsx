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
import { getSession } from "@/lib/admin/session";
import type { StockItem } from "@/lib/admin/types";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { formatDateTime } from "@/lib/datetime";

type BranchOpt = {
  id: string;
  code: string;
  name: string;
  is_default: boolean;
  is_active: boolean;
};

type LineDraft = {
  key: string;
  stock_item_id: string;
  qty: string;
};

type TransferRow = {
  id: string;
  number: string;
  from_branch_code: string;
  from_branch_name: string;
  to_branch_code: string;
  to_branch_name: string;
  notes: string;
  transferred_at: string;
  line_count: number;
  lines: {
    id: string;
    from_stock_item_name: string;
    from_stock_item_sku: string;
    from_stock_item_unit: string;
    qty: string;
  }[];
};

function newLine(stockId = ""): LineDraft {
  return {
    key: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    stock_item_id: stockId,
    qty: "",
  };
}

export default function TransferPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [branches, setBranches] = useState<BranchOpt[]>([]);
  const [fromId, setFromId] = useState("");
  const [toId, setToId] = useState("");
  const [sourceItems, setSourceItems] = useState<StockItem[]>([]);
  const [rows, setRows] = useState<TransferRow[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [detail, setDetail] = useState<TransferRow | null>(null);
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<LineDraft[]>([newLine()]);

  const loadTransfers = useCallback(async () => {
    const list = await api<TransferRow[]>("/inventory/transfers/?scope=all&limit=50", {
      remember: true,
    });
    setRows(list);
  }, []);

  const loadSourceStock = useCallback(async (branchId: string) => {
    if (!branchId) {
      setSourceItems([]);
      return;
    }
    const stock = await api<StockItem[]>(
      `/inventory/items/?branch=${encodeURIComponent(branchId)}`,
    );
    setSourceItems(stock);
    setLines((prev) => {
      const first = stock[0]?.id || "";
      if (prev.length === 1 && !prev[0].qty) {
        return [{ ...prev[0], stock_item_id: first }];
      }
      return prev.map((l) =>
        stock.some((s) => s.id === l.stock_item_id)
          ? l
          : { ...l, stock_item_id: first },
      );
    });
  }, []);

  const bootstrap = useCallback(async () => {
    try {
      const list = await api<BranchOpt[]>("/branches/", { remember: true });
      setBranches(list);
      const saved = getSession().branchId;
      const from =
        list.find((b) => b.id === saved)?.id ||
        list.find((b) => b.is_default)?.id ||
        list[0]?.id ||
        "";
      const to =
        list.find((b) => b.id !== from)?.id || list[1]?.id || list[0]?.id || "";
      setFromId(from);
      setToId(to);
      if (from) await loadSourceStock(from);
      await loadTransfers();
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
    setLoaded(true);
  }, [loadSourceStock, loadTransfers, router]);

  // A quiet refresh brought different lists: show them, keeping the form as it is (bootstrap
  // would reset From / To; the From branch's stock is never remembered, so it stays live).
  const refresh = useCallback(async () => {
    try {
      setBranches(await api<BranchOpt[]>("/branches/", { remember: true }));
      await loadTransfers();
    } catch {
      /* keep what is shown; the next load shows any error */
    }
  }, [loadTransfers]);

  useRememberedRefresh(refresh);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void bootstrap();
  }, [bootstrap, router, session.ready, session.token]);

  async function onFromChange(next: string) {
    setFromId(next);
    setBusy(true);
    try {
      await loadSourceStock(next);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Load stock failed");
    } finally {
      setBusy(false);
    }
  }

  function updateLine(key: string, patch: Partial<LineDraft>) {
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
      if (!fromId || !toId) {
        setError("Pick from and to branches");
        return;
      }
      if (fromId === toId) {
        setError("From and to branches must differ");
        return;
      }
      const payloadLines = lines
        .filter((l) => l.stock_item_id && l.qty)
        .map((l) => ({ stock_item_id: l.stock_item_id, qty: l.qty }));
      if (payloadLines.length === 0) {
        setError("Add at least one line with qty");
        return;
      }
      const created = await api<TransferRow>("/inventory/transfers/", {
        method: "POST",
        body: {
          from_branch_id: fromId,
          to_branch_id: toId,
          notes: notes.trim(),
          lines: payloadLines,
        },
      });
      setNote(
        `Posted ${created.number}: ${created.from_branch_code} → ${created.to_branch_code}`,
      );
      setNotes("");
      setLines([newLine(sourceItems[0]?.id || "")]);
      setFormOpen(false);
      await loadSourceStock(fromId);
      await loadTransfers();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Transfer failed");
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

  async function openDetail(row: TransferRow) {
    setFormOpen(false);
    setDetail(row);
    try {
      const fresh = await api<TransferRow>(`/inventory/transfers/${row.id}/`);
      setDetail(fresh);
    } catch {
      /* keep list snapshot */
    }
  }

  function closeDetail() {
    setDetail(null);
  }

  return (
    <>

      <p className="muted">
        Move qty between shops. Dest SKU created automatically if missing. Needs 2+
        active branches.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      {loaded && branches.length < 2 ? (
        <section className="panel" style={{ marginTop: "1rem" }}>
          <p className="muted">
            Only one branch — create another under Branches (plan feature{" "}
            <code>tenant.branches</code>) before transferring.
          </p>
        </section>
      ) : null}

      <AdminDrawer open={formOpen} title="Add transfer" onClose={closeForm} wide>
          <form onSubmit={onSubmit}>
            <div className="grid-2">
              <div className="field">
                <label htmlFor="from">From</label>
                <select
                  id="from"
                  value={fromId}
                  disabled={busy}
                  onChange={(e) => void onFromChange(e.target.value)}
                >
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name} ({b.code})
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="to">To</label>
                <select
                  id="to"
                  value={toId}
                  disabled={busy}
                  onChange={(e) => setToId(e.target.value)}
                >
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name} ({b.code})
                    </option>
                  ))}
                </select>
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

            <h3 style={{ marginTop: "1rem" }}>Lines (source stock)</h3>
            {sourceItems.length === 0 ? (
              <p className="muted">No stock items on source branch.</p>
            ) : (
              lines.map((line, idx) => (
                <div
                  key={line.key}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "2fr 1fr auto",
                    gap: "0.5rem",
                    alignItems: "end",
                    marginBottom: "0.5rem",
                  }}
                >
                  <div className="field" style={{ marginBottom: 0 }}>
                    {idx === 0 ? <label htmlFor={`xfer-${line.key}-item`}>Item</label> : null}
                    <select
                      id={`xfer-${line.key}-item`}
                      aria-label={idx === 0 ? undefined : `Item, line ${idx + 1}`}
                      value={line.stock_item_id}
                      disabled={busy}
                      onChange={(e) =>
                        updateLine(line.key, { stock_item_id: e.target.value })
                      }
                      required
                    >
                      {sourceItems.map((i) => (
                        <option key={i.id} value={i.id}>
                          {i.name} ({i.sku}) · {i.qty_on_hand} {i.unit}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field" style={{ marginBottom: 0 }}>
                    {idx === 0 ? <label htmlFor={`xfer-${line.key}-qty`}>Qty</label> : null}
                    <input
                      id={`xfer-${line.key}-qty`}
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
              ))
            )}
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <AdminAction
                type="button"
                className="btn btn-secondary"
                disabled={busy || sourceItems.length === 0}
                onClick={() =>
                  setLines((prev) => [...prev, newLine(sourceItems[0]?.id || "")])
                }
                icon="plus"
                label="Add line"
                showLabel
              />
              <AdminAction
                type="submit"
                className="btn btn-primary"
                disabled={busy || sourceItems.length === 0}
                icon="transfer"
                label="Add transfer"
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
          <h2>Recent transfers</h2>
          {branches.length >= 2 ? (
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="plus"
              label="Add transfer"
              showLabel
              disabled={busy}
              onClick={openAdd}
            />
          ) : null}
        </div>
        {!loaded ? (
          <AdminListSkeleton />
        ) : rows.length === 0 ? (
          <AdminEmptyState
            icon="transfer"
            title="No transfers yet"
            description="Move stock between branches when you have 2+ shops."
            actionLabel={branches.length >= 2 ? "Add transfer" : undefined}
            onAction={branches.length >= 2 ? openAdd : undefined}
          />
        ) : (
          <div className="admin-card-grid admin-doc-card-grid" role="list" aria-label="Recent transfers">
            {rows.map((r) => (
              <article
                key={r.id}
                className={`admin-entity-card admin-doc-card is-clickable${detail?.id === r.id ? " is-selected" : ""}`}
                data-status="reserved"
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
                    <AdminIcon name="transfer" />
                  </span>
                  <span className="admin-status" data-status="reserved">
                    {r.line_count} line{r.line_count === 1 ? "" : "s"}
                  </span>
                </div>
                <div className="admin-entity-card-body">
                  <strong className="admin-entity-card-title">{r.number}</strong>
                  <span className="admin-entity-card-subtitle">
                    {r.from_branch_code} → {r.to_branch_code}
                  </span>
                  <span className="admin-entity-card-meta">{formatDateTime(r.transferred_at)}</span>
                  {r.notes ? <span className="admin-entity-card-meta">{r.notes}</span> : null}
                  <ul className="admin-doc-card-lines">
                    {r.lines.slice(0, 3).map((l) => (
                      <li key={l.id}>
                        {l.from_stock_item_name}: {l.qty} {l.from_stock_item_unit}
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
        title={detail ? detail.number : "Transfer"}
        onClose={closeDetail}
        wide
      >
        {detail ? (
          <div className="admin-detail-block">
            <div className="admin-detail-status">
              <span className="admin-status" data-status="reserved">Transfer</span>
              <span className="muted">
                {detail.line_count} line{detail.line_count === 1 ? "" : "s"}
              </span>
            </div>
            <div className="admin-detail-grid">
              <div className="admin-detail-field">
                <span>From</span>
                <strong>
                  {detail.from_branch_name} ({detail.from_branch_code})
                </strong>
              </div>
              <div className="admin-detail-field">
                <span>To</span>
                <strong>
                  {detail.to_branch_name} ({detail.to_branch_code})
                </strong>
              </div>
              <div className="admin-detail-field">
                <span>Transferred</span>
                <strong>{formatDateTime(detail.transferred_at)}</strong>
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
                      <strong>{l.from_stock_item_name}</strong>
                      <span className="muted">{l.from_stock_item_sku}</span>
                    </span>
                    <strong>
                      {l.qty} {l.from_stock_item_unit}
                    </strong>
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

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
import { useAdminSession } from "@/lib/admin/useAdminSession";
import type { TableRow } from "@/lib/admin/types";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

export default function TablesPage() {
  const router = useRouter();
  const session = useAdminSession();
  const { confirm, dialog } = useConfirmDialog();
  const [rows, setRows] = useState<TableRow[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [capacity, setCapacity] = useState("4");
  const [editingId, setEditingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await api<TableRow[]>("/tables/", { remember: true });
      setRows(data);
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

  function resetForm() {
    setEditingId(null);
    setCode("");
    setName("");
    setCapacity("4");
    setFormOpen(false);
  }

  function openAdd() {
    setEditingId(null);
    setCode("");
    setName("");
    setCapacity("4");
    setFormOpen(true);
  }

  function startEdit(t: TableRow) {
    setEditingId(t.id);
    setCode(t.code);
    setName(t.name || t.display_name);
    setCapacity(String(t.capacity));
    setFormOpen(true);
  }

  async function onSave(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = {
        code: code.trim(),
        name: name.trim() || code.trim(),
        capacity: Number(capacity) || 4,
      };
      if (editingId) {
        await api(`/tables/${editingId}/`, { method: "PATCH", body });
      } else {
        await api<TableRow>("/tables/", {
          method: "POST",
          body: { ...body, sort_order: rows.length },
        });
      }
      resetForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function removeTable(t: TableRow) {
    const ok = await confirm({
      title: `Remove table ${t.code}?`,
      body: "It is removed from the POS floor.",
      confirmLabel: "Remove table",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/tables/${t.id}/`, { method: "DELETE" });
      if (editingId === t.id) resetForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Remove failed");
    } finally {
      setBusy(false);
    }
  }

  async function setStatus(id: string, status: string) {
    setBusy(true);
    setError(null);
    try {
      await api(`/tables/${id}/status/`, {
        method: "POST",
        body: { status },
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Status update failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {dialog}
      <section className="panel">
        <div className="admin-panel-head">
          <h2>Floor plan</h2>
          {rows.length > 0 ? (
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="plus"
              label="Add table"
              showLabel
              disabled={busy}
              onClick={openAdd}
            />
          ) : null}
          <p className="muted">Floor seats for POS. Blocked tables cannot open tickets.</p>
        </div>
        {error ? <div className="error">{error}</div> : null}
        {!loaded ? (
          <AdminListSkeleton />
        ) : rows.length === 0 ? (
          <AdminEmptyState
            icon="restaurant"
            title="No tables yet"
            description="Add your first table to set up the floor for POS."
            actionLabel="Add table"
            onAction={openAdd}
          />
        ) : (
          <div className="admin-floor-grid" role="list" aria-label="Restaurant tables">
            {rows.map((t) => (
              <article
                key={t.id}
                className={`admin-floor-card${editingId === t.id ? " is-editing" : ""}`}
                data-status={t.status}
                role="listitem"
              >
                <div className="admin-floor-card-top">
                  <span className="admin-floor-card-icon" aria-hidden="true">
                    <AdminIcon name="restaurant" />
                  </span>
                  <span className="admin-status" data-status={t.status}>{t.status}</span>
                </div>
                <div className="admin-floor-card-body">
                  <strong className="admin-floor-card-code">{t.code}</strong>
                  <span className="admin-floor-card-name">{t.display_name}</span>
                  <span className="admin-floor-card-meta">{t.capacity} seats</span>
                </div>
                <div className="admin-floor-card-actions">
                  <AdminAction
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy}
                    onClick={() => startEdit(t)}
                    icon="edit"
                    label={`Edit · ${t.code}`}
                  />
                  {t.status === "blocked" ? (
                    <AdminAction
                      type="button"
                      className="btn btn-primary"
                      disabled={busy}
                      onClick={() => void setStatus(t.id, "free")}
                      icon="unlock"
                      label={`Unblock · ${t.code}`}
                    />
                  ) : t.status === "free" || t.status === "reserved" ? (
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => void setStatus(t.id, "blocked")}
                      icon="block"
                      label={`Block · ${t.code}`}
                    />
                  ) : null}
                  {t.status !== "occupied" ? (
                    <AdminAction
                      type="button"
                      className="btn btn-danger"
                      disabled={busy}
                      onClick={() => void removeTable(t)}
                      icon="trash"
                      label={`Remove · ${t.code}`}
                    />
                  ) : (
                    <span className="admin-floor-card-note">Open ticket</span>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <AdminDrawer
        open={formOpen}
        title={editingId ? "Edit table" : "Add table"}
        onClose={resetForm}
      >
        <form onSubmit={onSave}>
          <div className="field">
            <label htmlFor="code">Code</label>
            <input
              id="code"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="T9"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="name">Name</label>
            <input
              id="name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Patio 9"
            />
          </div>
          <div className="field">
            <label htmlFor="capacity">Seats</label>
            <input
              id="capacity"
              type="number"
              min={1}
              value={capacity}
              onChange={(e) => setCapacity(e.target.value)}
            />
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction
              className="btn btn-primary"
              type="submit"
              disabled={busy}
              icon={editingId ? "save" : "plus"}
              label={editingId ? "Save table" : "Add table"}
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={resetForm}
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

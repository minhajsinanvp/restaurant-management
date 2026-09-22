"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminShell } from "@/components/admin/AdminShell";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import type { TableRow } from "@/lib/admin/types";

export default function TablesPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<TableRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [capacity, setCapacity] = useState("4");
  const [editingId, setEditingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await api<TableRow[]>("/tables/");
      setRows(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [router]);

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
  }

  function startEdit(t: TableRow) {
    setEditingId(t.id);
    setCode(t.code);
    setName(t.name || t.display_name);
    setCapacity(String(t.capacity));
    document.getElementById("code")?.focus();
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
    if (!window.confirm(`Remove table ${t.code} from floor?`)) return;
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
    <AdminShell>
      <div className="admin-split">
        <section className="panel">
          <h2>Floor plan</h2>
          <p className="muted">Floor seats for POS. Blocked tables cannot open tickets.</p>
          {error ? <div className="error">{error}</div> : null}
          <div className="admin-table-region">
            <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
            <div className="admin-table-scroll" role="region" aria-label="Restaurant tables" tabIndex={0}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Name</th>
                    <th>Seats</th>
                    <th>Status</th>
                    <th className="admin-actions-heading">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((t) => (
                    <tr key={t.id}>
                      <td>
                        <strong>{t.code}</strong>
                      </td>
                      <td>{t.display_name}</td>
                      <td>{t.capacity}</td>
                      <td><span className="admin-status" data-status={t.status}>{t.status}</span></td>
                      <td>
                        <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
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
                            <span className="muted">open ticket</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                  {rows.length === 0 ? <tr><td colSpan={5} className="admin-empty">No tables yet. Add your first table to set up the floor.</td></tr> : null}
                </tbody>
              </table>
            </div>
          </div>
        </section>
        <section className="panel">
          <h2>{editingId ? "Edit table" : "Add table"}</h2>
          <form onSubmit={onSave}>
            <div className="form-row">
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
            </div>
            <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.85rem", flexWrap: "wrap" }}>
              <AdminAction
                className="btn btn-primary"
                type="submit"
                disabled={busy}
                icon={editingId ? "save" : "plus"}
                label={editingId ? "Save table" : "Create table"}
              />
              {editingId ? (
                <AdminAction
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={resetForm}
                  icon="close"
                  label="Cancel"
                />
              ) : null}
            </div>
          </form>
        </section>
      </div>
    </AdminShell>
  );
}

"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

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
      <div className="grid-2">
        <section className="panel">
          <h1>Tables</h1>
          <p className="muted">Floor seats for POS. Blocked tables cannot open tickets.</p>
          {error ? <div className="error">{error}</div> : null}
          <table className="table">
            <thead>
              <tr>
                <th>Code</th>
                <th>Name</th>
                <th>Seats</th>
                <th>Status</th>
                <th />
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
                  <td>{t.status}</td>
                  <td>
                    <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => startEdit(t)}
                        style={{ padding: "0.35rem 0.55rem", fontSize: "0.8rem" }}
                      >
                        Edit
                      </button>
                      {t.status === "blocked" ? (
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={busy}
                          onClick={() => void setStatus(t.id, "free")}
                          style={{ padding: "0.35rem 0.55rem", fontSize: "0.8rem" }}
                        >
                          Unblock
                        </button>
                      ) : t.status === "free" || t.status === "reserved" ? (
                        <button
                          type="button"
                          className="btn btn-ghost"
                          disabled={busy}
                          onClick={() => void setStatus(t.id, "blocked")}
                          style={{ padding: "0.35rem 0.55rem", fontSize: "0.8rem" }}
                        >
                          Block
                        </button>
                      ) : null}
                      {t.status !== "occupied" ? (
                        <button
                          type="button"
                          className="btn btn-danger"
                          disabled={busy}
                          onClick={() => void removeTable(t)}
                          style={{ padding: "0.35rem 0.55rem", fontSize: "0.8rem" }}
                        >
                          Remove
                        </button>
                      ) : (
                        <span className="muted">open ticket</span>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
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
              <button className="btn btn-primary" type="submit" disabled={busy}>
                {editingId ? "Save table" : "Create table"}
              </button>
              {editingId ? (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={resetForm}
                >
                  Cancel
                </button>
              ) : null}
            </div>
          </form>
        </section>
      </div>
    </AdminShell>
  );
}

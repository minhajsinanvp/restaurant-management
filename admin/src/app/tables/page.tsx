"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminShell } from "@/components/AdminShell";
import { api, ApiError } from "@/lib/api";
import { useAdminSession } from "@/lib/useAdminSession";
import type { TableRow } from "@/lib/types";

export default function TablesPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<TableRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [capacity, setCapacity] = useState("4");

  const load = useCallback(async () => {
    try {
      const data = await api<TableRow[]>("/tables/");
      setRows(data);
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

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api<TableRow>("/tables/", {
        method: "POST",
        body: {
          code: code.trim(),
          name: name.trim() || code.trim(),
          capacity: Number(capacity) || 4,
          sort_order: rows.length,
        },
      });
      setCode("");
      setName("");
      setCapacity("4");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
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
                        className="btn"
                        disabled={busy}
                        onClick={() => void setStatus(t.id, "blocked")}
                        style={{
                          padding: "0.35rem 0.55rem",
                          fontSize: "0.8rem",
                          background: "#eee",
                          color: "var(--ink)",
                        }}
                      >
                        Block
                      </button>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="panel">
          <h2>Add table</h2>
          <form onSubmit={onCreate}>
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
            <button
              className="btn btn-primary"
              type="submit"
              disabled={busy}
              style={{ marginTop: "0.85rem", width: "100%" }}
            >
              Create table
            </button>
          </form>
        </section>
      </div>
    </AdminShell>
  );
}

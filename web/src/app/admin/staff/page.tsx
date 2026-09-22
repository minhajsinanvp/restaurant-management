"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminShell } from "@/components/admin/AdminShell";
import { api, ApiError } from "@/lib/admin/api";
import { staffLabel } from "@/lib/staffLabel";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type StaffUser = {
  id: string;
  username: string;
  email: string;
  role: string;
  is_active: boolean;
  date_joined: string;
};

const ROLES = [
  { value: "waiter", label: "Waiter" },
  { value: "kitchen", label: "Kitchen" },
  { value: "cashier", label: "Cashier" },
  { value: "staff", label: "Staff" },
  { value: "manager", label: "Manager" },
];

export default function StaffPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<StaffUser[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("waiter");
  const [resetUser, setResetUser] = useState<StaffUser | null>(null);
  const [resetPassword, setResetPassword] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await api<StaffUser[]>("/staff/");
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

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await api("/staff/", {
        method: "POST",
        body: { username: username.trim(), password, role },
      });
      setUsername("");
      setPassword("");
      setRole("waiter");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(user: StaffUser) {
    if (user.id === session.user?.id) {
      setError("Cannot change your own active status");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await api(`/staff/${user.id}/active/`, {
        method: "POST",
        body: { is_active: !user.is_active },
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Update failed");
    } finally {
      setBusy(false);
    }
  }

  async function onResetPassword(e: FormEvent) {
    e.preventDefault();
    if (!resetUser) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await api(`/staff/${resetUser.id}/password/`, {
        method: "POST",
        body: { password: resetPassword },
      });
      setNote(`Password updated for ${staffLabel(resetUser)}`);
      setResetUser(null);
      setResetPassword("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Password reset failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>
      <div className="admin-split">
        <section className="panel">
          <h2>Team directory</h2>
          <p className="muted">
            Logins for POS / KDS. Shop code · username · password (email not required).
          </p>
          {error ? <div className="error">{error}</div> : null}
          {note ? (
            <div
              className="panel"
              style={{ marginBottom: "1rem", background: "#dff3ec", color: "var(--mint)" }}
            >
              {note}
            </div>
          ) : null}
          <div className="admin-table-region">
            <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
            <div className="admin-table-scroll" role="region" aria-label="Staff directory" tabIndex={0}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Username</th>
                    <th>Role</th>
                    <th>Status</th>
                    <th className="admin-actions-heading">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((u) => (
                    <tr key={u.id}>
                      <td>{staffLabel(u)}</td>
                      <td>{u.role}</td>
                      <td><span className="admin-status" data-status={u.is_active ? "active" : "off"}>{u.is_active ? "active" : "off"}</span></td>
                      <td style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                        {u.role === "owner" ? (
                          <span className="muted">—</span>
                        ) : (
                          <>
                            <AdminAction
                              type="button"
                              className="btn btn-primary"
                              disabled={busy}
                              onClick={() => void toggleActive(u)}
                              icon="power"
                              label={`${u.is_active ? "Deactivate" : "Activate"} · ${staffLabel(u)}`}
                            />
                            <AdminAction
                              type="button"
                              className="btn btn-secondary"
                              disabled={busy}
                              onClick={() => {
                                setResetUser(u);
                                setResetPassword("");
                                setNote(null);
                                setError(null);
                              }}
                              icon="key"
                              label={`Set password · ${staffLabel(u)}`}
                            />
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                  {rows.length === 0 ? <tr><td colSpan={4} className="admin-empty">Your team will appear here. Add a staff login to get started.</td></tr> : null}
                </tbody>
              </table>
            </div>
          </div>

          {resetUser ? (
            <form onSubmit={onResetPassword} style={{ marginTop: "1.25rem" }}>
              <h2>Set password · {staffLabel(resetUser)}</h2>
              <p className="muted">Min 8 characters. Forces re-login on POS/KDS.</p>
              <div className="field">
                <label htmlFor="reset-password">New password</label>
                <input
                  id="reset-password"
                  type="password"
                  value={resetPassword}
                  onChange={(e) => setResetPassword(e.target.value)}
                  minLength={8}
                  required
                  autoFocus
                />
              </div>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <AdminAction
                  className="btn btn-primary"
                  type="submit"
                  disabled={busy}
                  icon="save"
                  label="Save password"
                />
                <AdminAction
                  className="btn btn-ghost"
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setResetUser(null);
                    setResetPassword("");
                  }}
                  icon="close"
                  label="Cancel"
                />
              </div>
            </form>
          ) : null}
        </section>

        <section className="panel">
          <h2>Add staff</h2>
          <form onSubmit={onCreate}>
            <div className="field">
              <label htmlFor="username">Username</label>
              <input
                id="username"
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="cashier"
                autoComplete="off"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="password">Password</label>
              <input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                minLength={8}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="role">Role</label>
              <select
                id="role"
                value={role}
                onChange={(e) => setRole(e.target.value)}
              >
                {ROLES.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            </div>
            <AdminAction
              className="btn btn-primary"
              type="submit"
              disabled={busy}
              icon="plus"
              label="Create login"
            />
          </form>
        </section>
      </div>
    </AdminShell>
  );
}

"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { api, ApiError } from "@/lib/admin/api";
import { staffLabel } from "@/lib/staffLabel";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import { APP_MODULE } from "@/lib/planGates";

type StaffUser = {
  id: string;
  username: string;
  email: string;
  role: string;
  is_active: boolean;
  date_joined: string;
  has_manager_pin?: boolean;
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
  // Kitchen role only with the Kitchen screen on (the server refuses it otherwise); the
  // "waiters can bill" switch only with POS billing on.
  const shop = useTenantFeatures(session.ready && !!session.token);
  const kdsOn = shop.has(APP_MODULE.kds);
  const posOn = shop.has(APP_MODULE.pos);
  const roleOptions = ROLES.filter((r) => r.value !== "kitchen" || kdsOn);
  const isOwner = session.user?.role === "owner";
  const [rows, setRows] = useState<StaffUser[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("waiter");
  const [resetUser, setResetUser] = useState<StaffUser | null>(null);
  const resetPasswordRef = useRef<HTMLInputElement>(null);
  // Move focus to the password field when a staff member's "Set password" is opened.
  useEffect(() => {
    if (resetUser) resetPasswordRef.current?.focus();
  }, [resetUser]);
  const [resetPassword, setResetPassword] = useState("");
  const [editUser, setEditUser] = useState<StaffUser | null>(null);
  const [editName, setEditName] = useState("");
  const [editRole, setEditRole] = useState("waiter");
  // Edit keeps the person's current role listed even when it can't be picked any more
  // (kitchen with the Kitchen screen off); only the owner can make someone a manager.
  const editRoleOptions = ROLES.filter(
    (r) =>
      r.value === editUser?.role ||
      ((r.value !== "kitchen" || kdsOn) && (r.value !== "manager" || isOwner)),
  );
  const [waitersCanBill, setWaitersCanBill] = useState(true);
  const [settingsBusy, setSettingsBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [data, prefs] = await Promise.all([
        api<StaffUser[]>("/staff/"),
        api<{ waiters_can_bill: boolean }>("/tenant/settings/").catch(() => ({
          waiters_can_bill: true,
        })),
      ]);
      setRows(data);
      setWaitersCanBill(Boolean(prefs.waiters_can_bill));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [router]);

  async function toggleWaitersCanBill() {
    const next = !waitersCanBill;
    setSettingsBusy(true);
    setError(null);
    setNote(null);
    try {
      const prefs = await api<{ waiters_can_bill: boolean }>("/tenant/settings/", {
        method: "PATCH",
        body: { waiters_can_bill: next },
      });
      setWaitersCanBill(Boolean(prefs.waiters_can_bill));
      setNote(
        prefs.waiters_can_bill
          ? "Waiters can create and close bills."
          : "Waiters can no longer create or close bills.",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save setting");
    } finally {
      setSettingsBusy(false);
    }
  }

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
      setFormOpen(false);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  function openAdd() {
    setUsername("");
    setPassword("");
    setRole("waiter");
    setFormOpen(true);
  }

  function closeForm() {
    setUsername("");
    setPassword("");
    setRole("waiter");
    setFormOpen(false);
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

  function openEdit(user: StaffUser) {
    setResetUser(null);
    setResetPassword("");
    setEditUser(user);
    setEditName(user.username);
    setEditRole(user.role);
    setNote(null);
    setError(null);
  }

  function closeEdit() {
    setEditUser(null);
    setEditName("");
  }

  async function onEdit(e: FormEvent) {
    e.preventDefault();
    if (!editUser) return;
    const body: { username?: string; role?: string } = {};
    if (editName.trim() !== editUser.username) body.username = editName.trim();
    if (editRole !== editUser.role) body.role = editRole;
    if (!body.username && !body.role) {
      closeEdit();
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const saved = await api<StaffUser>(`/staff/${editUser.id}/`, {
        method: "PATCH",
        body,
      });
      setNote(
        body.role
          ? `Saved · ${staffLabel(saved)}. Signed out on all devices: they sign in again to get the new role.`
          : `Saved · ${staffLabel(saved)} now signs in with this name.`,
      );
      closeEdit();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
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
    <>
      {posOn ? (
        <section className="panel" style={{ marginBottom: "1rem" }}>
          <div className="admin-panel-head">
            <h2>POS permissions</h2>
            <p className="muted">
              Control whether waiters can open bills and take payment. Default is on.
            </p>
          </div>
          <label
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: "0.75rem",
              cursor: settingsBusy ? "wait" : "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={waitersCanBill}
              disabled={settingsBusy || busy}
              onChange={() => void toggleWaitersCanBill()}
              style={{ marginTop: "0.25rem" }}
            />
            <span>
              <strong>Waiters can create bills</strong>
              <br />
              <span className="muted">
                When off, waiters can still take orders and send to kitchen, but
                billing is for cashier / manager / owner only.
              </span>
            </span>
          </label>
        </section>
      ) : null}
      <section className="panel">
          <div className="admin-panel-head">
            <h2>Team directory</h2>
            {rows.length > 0 ? (
              <AdminAction
                type="button"
                className="btn btn-primary"
                icon="plus"
                label="Add staff"
                showLabel
                disabled={busy}
                onClick={openAdd}
              />
            ) : null}
            <p className="muted">
              Logins for POS / KDS. Shop code · username · password (email not required).
            </p>
          </div>
          {error ? <div className="error">{error}</div> : null}
          {note ? (
            <div
              className="panel"
              style={{ marginBottom: "1rem", background: "#dff3ec", color: "var(--mint)" }}
            >
              {note}
            </div>
          ) : null}
          {rows.length === 0 ? (
            <AdminEmptyState
              icon="team"
              title="No staff yet"
              description="Add a login so your team can open POS and KDS."
              actionLabel="Add staff"
              onAction={openAdd}
            />
          ) : (
            <div className="admin-card-grid" role="list" aria-label="Staff directory">
              {rows.map((u) => {
                const label = staffLabel(u);
                const status = u.is_active ? "active" : "off";
                return (
                  <article
                    key={u.id}
                    className={`admin-entity-card${
                      resetUser?.id === u.id || editUser?.id === u.id ? " is-selected" : ""
                    }`}
                    data-status={status}
                    role="listitem"
                  >
                    <div className="admin-entity-card-top">
                      <span className="admin-entity-card-icon" aria-hidden="true">
                        {label.slice(0, 1).toUpperCase()}
                      </span>
                      <span className="admin-status" data-status={status}>
                        {u.is_active ? "active" : "off"}
                      </span>
                    </div>
                    <div className="admin-entity-card-body">
                      <strong className="admin-entity-card-title">{label}</strong>
                      <span className="admin-entity-card-subtitle">{u.role}</span>
                      {u.role === "owner" ? (
                        <span className="admin-entity-card-meta">Shop owner</span>
                      ) : null}
                      {u.role === "owner" || u.role === "manager" ? (
                        <span
                          className="admin-entity-card-meta"
                          title="Approval PIN for voids, discounts and refunds (set on the Account page)"
                        >
                          {u.has_manager_pin ? "PIN set" : "No approval PIN"}
                        </span>
                      ) : null}
                    </div>
                    <div className="admin-entity-card-actions">
                      {u.role === "owner" ? (
                        <span className="admin-entity-card-note">Protected</span>
                      ) : (
                        <>
                          <AdminAction
                            type="button"
                            className="btn btn-primary"
                            disabled={busy}
                            onClick={() => void toggleActive(u)}
                            icon="power"
                            label={`${u.is_active ? "Deactivate" : "Activate"} · ${label}`}
                          />
                          <AdminAction
                            type="button"
                            className="btn btn-secondary"
                            disabled={busy}
                            onClick={() => openEdit(u)}
                            icon="edit"
                            label={`Edit · ${label}`}
                          />
                          <AdminAction
                            type="button"
                            className="btn btn-secondary"
                            disabled={busy}
                            onClick={() => {
                              closeEdit();
                              setResetUser(u);
                              setResetPassword("");
                              setNote(null);
                              setError(null);
                            }}
                            icon="password"
                            label={`Set password · ${label}`}
                          />
                        </>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}

          {resetUser ? (
            <form onSubmit={onResetPassword} style={{ marginTop: "1.25rem" }}>
              <h2>Set password · {staffLabel(resetUser)}</h2>
              <p className="muted">Min 8 characters. Forces re-login on POS/KDS.</p>
              <div className="field">
                <label htmlFor="reset-password">New password</label>
                <input
                  ref={resetPasswordRef}
                  id="reset-password"
                  type="password"
                  value={resetPassword}
                  onChange={(e) => setResetPassword(e.target.value)}
                  minLength={8}
                  required
                />
              </div>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <AdminAction
                  className="btn btn-primary"
                  type="submit"
                  disabled={busy}
                  icon="save"
                  label="Save password"
                  showLabel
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
                  showLabel
                />
              </div>
            </form>
          ) : null}
        </section>

      <AdminDrawer open={formOpen} title="Add staff" onClose={closeForm}>
            <form id="admin-add-staff" onSubmit={onCreate}>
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
                  {roleOptions.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}
                    </option>
                  ))}
                </select>
              </div>
              <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                <AdminAction
                  className="btn btn-primary"
                  type="submit"
                  disabled={busy}
                  icon="plus"
                  label="Add staff"
                  showLabel
                />
                <AdminAction
                  className="btn btn-ghost"
                  type="button"
                  disabled={busy}
                  onClick={closeForm}
                  icon="close"
                  label="Cancel"
                  showLabel
                />
              </div>
            </form>
      </AdminDrawer>

      <AdminDrawer
        open={!!editUser}
        title={editUser ? `Edit · ${staffLabel(editUser)}` : "Edit staff"}
        onClose={closeEdit}
      >
        <form id="admin-edit-staff" onSubmit={onEdit}>
          {error ? (
            <div className="error" role="alert">
              {error}
            </div>
          ) : null}
          <div className="field">
            <label htmlFor="edit-username">Sign-in name</label>
            <input
              id="edit-username"
              type="text"
              value={editName}
              onChange={(e) => {
                setEditName(e.target.value);
                setError(null);
              }}
              autoComplete="off"
              required
            />
          </div>
          {editUser && editName.trim() !== editUser.username ? (
            <p className="muted" style={{ marginTop: 0 }}>
              They sign in with the new name from now on. Bills already printed keep the old
              name.
            </p>
          ) : null}
          <div className="field">
            <label htmlFor="edit-role">Role</label>
            <select
              id="edit-role"
              value={editRole}
              onChange={(e) => {
                setEditRole(e.target.value);
                setError(null);
              }}
            >
              {editRoleOptions.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
          {editUser && editRole !== editUser.role ? (
            <p className="muted" style={{ marginTop: 0 }}>
              Changing the role signs them out on every device. They sign in again to get the
              new screens.
            </p>
          ) : null}
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction
              className="btn btn-primary"
              type="submit"
              disabled={busy}
              icon="save"
              label="Save"
              showLabel
            />
            <AdminAction
              className="btn btn-ghost"
              type="button"
              disabled={busy}
              onClick={closeEdit}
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

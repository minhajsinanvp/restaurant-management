"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { api, ApiError } from "@/lib/admin/api";
import {
  canSignIn,
  editStaffBody,
  fullNameProblem,
  JOB_SUGGESTIONS,
  jobProblem,
  newStaffBody,
  newStaffProblem,
  PASSWORD_MIN,
  phoneProblem,
  staffDisplayName as staffLabel,
  staffSubtitle,
  type StaffUser,
} from "@/lib/staffPeople";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import { APP_MODULE } from "@/lib/planGates";

const ROLES = [
  { value: "waiter", label: "Waiter" },
  { value: "kitchen", label: "Kitchen" },
  { value: "cashier", label: "Cashier" },
  { value: "staff", label: "Staff" },
  { value: "manager", label: "Manager" },
];

const JOB_LIST_ID = "admin-staff-jobs";

/** The API's message, with its Ref so support can trace it. */
function errorText(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  const msg = err.message || fallback;
  return err.requestId && !msg.includes(err.requestId) ? `${msg} (Ref: ${err.requestId})` : msg;
}

/** Name / Phone / Job boxes shared by Add staff and Edit. */
function PersonFields({
  idPrefix,
  fullName,
  phone,
  job,
  nameRequired,
  onFullName,
  onPhone,
  onJob,
}: {
  idPrefix: string;
  fullName: string;
  phone: string;
  job: string;
  nameRequired: boolean;
  onFullName: (v: string) => void;
  onPhone: (v: string) => void;
  onJob: (v: string) => void;
}) {
  return (
    <>
      <div className="field">
        <label htmlFor={`${idPrefix}-name`}>Name{nameRequired ? "" : " (optional)"}</label>
        <input
          id={`${idPrefix}-name`}
          type="text"
          value={fullName}
          onChange={(e) => onFullName(e.target.value)}
          placeholder="e.g. Ramu K"
          maxLength={80}
          autoComplete="off"
          required={nameRequired}
        />
      </div>
      <div className="field">
        <label htmlFor={`${idPrefix}-phone`}>Phone (optional)</label>
        <input
          id={`${idPrefix}-phone`}
          type="tel"
          inputMode="tel"
          value={phone}
          onChange={(e) => onPhone(e.target.value)}
          placeholder="98470 12345"
          maxLength={20}
          autoComplete="off"
        />
      </div>
      <div className="field">
        <label htmlFor={`${idPrefix}-job`}>Job (optional)</label>
        <input
          id={`${idPrefix}-job`}
          type="text"
          list={JOB_LIST_ID}
          value={job}
          onChange={(e) => onJob(e.target.value)}
          placeholder="Cook, Cleaner, Helper…"
          maxLength={40}
          autoComplete="off"
        />
      </div>
    </>
  );
}

export default function StaffPage() {
  const router = useRouter();
  const session = useAdminSession();
  // Kitchen role only with the Kitchen screen on (the server refuses it otherwise); the
  // "waiters can bill" switch only with POS billing on.
  const shop = useTenantFeatures(session.ready && !!session.token);
  const kdsOn = shop.has(APP_MODULE.kds);
  const posOn = shop.has(APP_MODULE.pos);
  const isOwner = session.user?.role === "owner";
  const roleOptions = ROLES.filter((r) => (r.value !== "kitchen" || kdsOn) && (r.value !== "manager" || isOwner));
  const [rows, setRows] = useState<StaffUser[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("waiter");
  // Add staff: "Can sign in" off = a cook / cleaner with no login (staff.md § Staff with no login).
  const [newCanSignIn, setNewCanSignIn] = useState(true);
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [job, setJob] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  // Give login (drawer) / Remove login (in-page confirm).
  const [giveUser, setGiveUser] = useState<StaffUser | null>(null);
  const [giveName, setGiveName] = useState("");
  const [givePassword, setGivePassword] = useState("");
  const [giveRole, setGiveRole] = useState("waiter");
  const [giveError, setGiveError] = useState<string | null>(null);
  const [removeUser, setRemoveUser] = useState<StaffUser | null>(null);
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
  const [editFullName, setEditFullName] = useState("");
  const [editPhone, setEditPhone] = useState("");
  const [editJob, setEditJob] = useState("");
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
      setError(errorText(err, "Load failed"));
    } finally {
      setLoaded(true);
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
      setError(errorText(err, "Could not save setting"));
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

  function resetForm() {
    setUsername("");
    setPassword("");
    setRole("waiter");
    setNewCanSignIn(true);
    setFullName("");
    setPhone("");
    setJob("");
    setFormError(null);
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    const form = { canSignIn: newCanSignIn, fullName, phone, job, username, password, role };
    const problem = newStaffProblem(form);
    if (problem) {
      setFormError(problem);
      return;
    }
    setBusy(true);
    setFormError(null);
    setError(null);
    setNote(null);
    try {
      const saved = await api<StaffUser>("/staff/", { method: "POST", body: newStaffBody(form) });
      setNote(
        newCanSignIn
          ? `Added ${staffLabel(saved)}.`
          : `Added ${staffLabel(saved)} with no login. They show in Attendance, Expenses and Payroll.`,
      );
      resetForm();
      setFormOpen(false);
      await load();
    } catch (err) {
      setFormError(errorText(err, "Create failed"));
    } finally {
      setBusy(false);
    }
  }

  function openAdd() {
    resetForm();
    setFormOpen(true);
  }

  function closeForm() {
    resetForm();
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
      setError(errorText(err, "Update failed"));
    } finally {
      setBusy(false);
    }
  }

  function closeSide() {
    setResetUser(null);
    setResetPassword("");
    setGiveUser(null);
  }

  function openEdit(user: StaffUser) {
    closeSide();
    setEditUser(user);
    setEditName(user.username);
    setEditRole(user.role);
    setEditFullName(user.full_name ?? "");
    setEditPhone(user.phone ?? "");
    setEditJob(user.job_title ?? "");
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
    const problem =
      fullNameProblem(editFullName, !canSignIn(editUser)) ?? phoneProblem(editPhone) ?? jobProblem(editJob);
    if (problem) {
      setError(problem);
      return;
    }
    const body = editStaffBody(editUser, {
      fullName: editFullName,
      phone: editPhone,
      job: editJob,
      username: editName,
      role: editRole,
    });
    if (Object.keys(body).length === 0) {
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
          : body.username
            ? `Saved · ${staffLabel(saved)} now signs in with this name.`
            : `Saved · ${staffLabel(saved)}.`,
      );
      closeEdit();
      await load();
    } catch (err) {
      setError(errorText(err, "Save failed"));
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
      setError(errorText(err, "Password reset failed"));
    } finally {
      setBusy(false);
    }
  }

  function openGive(user: StaffUser) {
    closeEdit();
    setResetUser(null);
    setGiveUser(user);
    setGiveName("");
    setGivePassword("");
    setGiveRole(roleOptions.some((r) => r.value === user.role) ? user.role : "waiter");
    setGiveError(null);
    setNote(null);
    setError(null);
  }

  async function onGiveLogin(e: FormEvent) {
    e.preventDefault();
    if (!giveUser) return;
    if (!giveName.trim()) {
      setGiveError("Write the sign-in name.");
      return;
    }
    if (givePassword.length < PASSWORD_MIN) {
      setGiveError(`Password: at least ${PASSWORD_MIN} characters.`);
      return;
    }
    setBusy(true);
    setGiveError(null);
    setNote(null);
    try {
      const saved = await api<StaffUser>(`/staff/${giveUser.id}/sign-in/`, {
        method: "POST",
        body: { can_sign_in: true, username: giveName.trim(), password: givePassword, role: giveRole },
      });
      setNote(`${staffLabel(saved)} can sign in now as “${saved.username}”.`);
      setGiveUser(null);
      setGivePassword("");
      await load();
    } catch (err) {
      setGiveError(errorText(err, "Could not give a login"));
    } finally {
      setBusy(false);
    }
  }

  async function onRemoveLogin() {
    if (!removeUser) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const saved = await api<StaffUser>(`/staff/${removeUser.id}/sign-in/`, {
        method: "POST",
        body: { can_sign_in: false },
      });
      setNote(`${staffLabel(saved)} can no longer sign in. Signed out on every device; they stay on the team.`);
      setRemoveUser(null);
      await load();
    } catch (err) {
      setError(errorText(err, "Could not remove the login"));
      setRemoveUser(null);
    } finally {
      setBusy(false);
    }
  }

  /** Remove login: not for yourself, an owner, or (as a manager) another manager. */
  function canRemoveLogin(u: StaffUser): boolean {
    if (!canSignIn(u) || u.role === "owner" || u.id === session.user?.id) return false;
    return isOwner || u.role !== "manager";
  }

  return (
    <>
      <datalist id={JOB_LIST_ID}>
        {JOB_SUGGESTIONS.map((j) => (
          <option key={j} value={j} />
        ))}
      </datalist>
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
              Everyone who works here. People with a login sign in with shop code · username ·
              password; cooks and cleaners can be added with no login.
            </p>
          </div>
          {error && !editUser ? (
            <div className="error" role="alert">
              {error}
            </div>
          ) : null}
          {note ? (
            <div
              className="panel"
              role="status"
              style={{ marginBottom: "1rem", background: "#dff3ec", color: "var(--mint)" }}
            >
              {note}
            </div>
          ) : null}
          {!loaded ? <p className="muted">Loading the team…</p> : null}
          {loaded && rows.length === 0 && !error ? (
            <AdminEmptyState
              icon="team"
              title="No staff yet"
              description="Add your team: a login for POS and KDS, or just a name for cooks and cleaners."
              actionLabel="Add staff"
              onAction={openAdd}
            />
          ) : null}
          {rows.length > 0 ? (
            <div className="admin-card-grid" role="list" aria-label="Staff directory">
              {rows.map((u) => {
                const label = staffLabel(u);
                const status = u.is_active ? "active" : "off";
                const login = canSignIn(u);
                return (
                  <article
                    key={u.id}
                    className={`admin-entity-card${
                      resetUser?.id === u.id || editUser?.id === u.id || giveUser?.id === u.id
                        ? " is-selected"
                        : ""
                    }`}
                    data-status={status}
                    role="listitem"
                  >
                    <div className="admin-entity-card-top">
                      <span className="admin-entity-card-icon" aria-hidden="true">
                        {label.slice(0, 1).toUpperCase()}
                      </span>
                      <span className="admin-staff-pills">
                        {!login ? <span className="admin-staff-pill">No login</span> : null}
                        <span className="admin-status" data-status={status}>
                          {u.is_active ? "active" : "off"}
                        </span>
                      </span>
                    </div>
                    <div className="admin-entity-card-body">
                      <strong className="admin-entity-card-title">{label}</strong>
                      <span className="admin-entity-card-subtitle">{staffSubtitle(u)}</span>
                      {login && u.full_name?.trim() && u.username ? (
                        <span className="admin-entity-card-meta">Signs in as {u.username}</span>
                      ) : null}
                      {u.phone ? <span className="admin-entity-card-meta">{u.phone}</span> : null}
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
                          {login ? (
                            <AdminAction
                              type="button"
                              className="btn btn-secondary"
                              disabled={busy}
                              onClick={() => {
                                closeEdit();
                                setGiveUser(null);
                                setResetUser(u);
                                setResetPassword("");
                                setNote(null);
                                setError(null);
                              }}
                              icon="password"
                              label={`Set password · ${label}`}
                            />
                          ) : (
                            <AdminAction
                              type="button"
                              className="btn btn-secondary"
                              disabled={busy}
                              onClick={() => openGive(u)}
                              icon="unlock"
                              label={`Give login · ${label}`}
                            />
                          )}
                          {canRemoveLogin(u) ? (
                            <AdminAction
                              type="button"
                              className="btn btn-secondary"
                              disabled={busy}
                              onClick={() => {
                                closeSide();
                                setRemoveUser(u);
                                setNote(null);
                                setError(null);
                              }}
                              icon="lock"
                              label={`Remove login · ${label}`}
                            />
                          ) : null}
                        </>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          ) : null}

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
            <form id="admin-add-staff" onSubmit={onCreate} noValidate>
              {formError ? (
                <div className="error" role="alert">
                  {formError}
                </div>
              ) : null}
              <div className="field">
                <label className="plan-module-switch admin-availability-switch" htmlFor="new-can-sign-in">
                  <input
                    id="new-can-sign-in"
                    type="checkbox"
                    role="switch"
                    checked={newCanSignIn}
                    aria-checked={newCanSignIn}
                    onChange={(e) => {
                      setNewCanSignIn(e.target.checked);
                      setFormError(null);
                    }}
                  />
                  <span className="plan-module-switch-track" aria-hidden="true">
                    <span className="plan-module-switch-thumb" />
                  </span>
                  <span className="admin-availability-switch-label">Can sign in</span>
                </label>
                <p className="muted" style={{ margin: "0.25rem 0 0" }}>
                  {newCanSignIn
                    ? "Gets a sign-in name and password for POS / KDS."
                    : "No login: for cooks, cleaners and helpers who never use the app. They still show in Attendance, Expenses and Payroll."}
                </p>
              </div>
              <PersonFields
                idPrefix="new"
                fullName={fullName}
                phone={phone}
                job={job}
                nameRequired={!newCanSignIn}
                onFullName={(v) => {
                  setFullName(v);
                  setFormError(null);
                }}
                onPhone={(v) => {
                  setPhone(v);
                  setFormError(null);
                }}
                onJob={setJob}
              />
              {newCanSignIn ? (
                <>
                  <div className="field">
                    <label htmlFor="username">Sign-in name</label>
                    <input
                      id="username"
                      type="text"
                      value={username}
                      onChange={(e) => {
                        setUsername(e.target.value);
                        setFormError(null);
                      }}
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
                      onChange={(e) => {
                        setPassword(e.target.value);
                        setFormError(null);
                      }}
                      minLength={PASSWORD_MIN}
                      autoComplete="new-password"
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="role">Role</label>
                    <select id="role" value={role} onChange={(e) => setRole(e.target.value)}>
                      {roleOptions.map((r) => (
                        <option key={r.value} value={r.value}>
                          {r.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </>
              ) : null}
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
        <form id="admin-edit-staff" onSubmit={onEdit} noValidate>
          {error ? (
            <div className="error" role="alert">
              {error}
            </div>
          ) : null}
          <PersonFields
            idPrefix="edit"
            fullName={editFullName}
            phone={editPhone}
            job={editJob}
            nameRequired={!!editUser && !canSignIn(editUser)}
            onFullName={(v) => {
              setEditFullName(v);
              setError(null);
            }}
            onPhone={(v) => {
              setEditPhone(v);
              setError(null);
            }}
            onJob={setEditJob}
          />
          {editUser && canSignIn(editUser) ? (
            <>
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
              {editName.trim() !== editUser.username ? (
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
              {editRole !== editUser.role ? (
                <p className="muted" style={{ marginTop: 0 }}>
                  Changing the role signs them out on every device. They sign in again to get the
                  new screens.
                </p>
              ) : null}
            </>
          ) : (
            <p className="muted" style={{ marginTop: 0 }}>
              No login. Use <strong>Give login</strong> on the card to let them sign in.
            </p>
          )}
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

      <AdminDrawer
        open={!!giveUser}
        title={giveUser ? `Give login · ${staffLabel(giveUser)}` : "Give login"}
        onClose={() => setGiveUser(null)}
      >
        <form id="admin-give-login" onSubmit={onGiveLogin} noValidate>
          {giveError ? (
            <div className="error" role="alert">
              {giveError}
            </div>
          ) : null}
          <p className="muted" style={{ marginTop: 0 }}>
            They sign in on POS / KDS with the shop code, this name and password.
          </p>
          <div className="field">
            <label htmlFor="give-username">Sign-in name</label>
            <input
              id="give-username"
              type="text"
              value={giveName}
              onChange={(e) => {
                setGiveName(e.target.value);
                setGiveError(null);
              }}
              placeholder="ramu"
              autoComplete="off"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="give-password">Password</label>
            <input
              id="give-password"
              type="password"
              value={givePassword}
              onChange={(e) => {
                setGivePassword(e.target.value);
                setGiveError(null);
              }}
              minLength={PASSWORD_MIN}
              autoComplete="new-password"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="give-role">Role</label>
            <select id="give-role" value={giveRole} onChange={(e) => setGiveRole(e.target.value)}>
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
              icon="unlock"
              label="Give login"
              showLabel
            />
            <AdminAction
              className="btn btn-ghost"
              type="button"
              disabled={busy}
              onClick={() => setGiveUser(null)}
              icon="close"
              label="Cancel"
              showLabel
            />
          </div>
        </form>
      </AdminDrawer>

      {removeUser ? (
        <ConfirmSheet
          title={`Remove login · ${staffLabel(removeUser)}?`}
          confirmLabel="Remove login"
          cancelLabel="Keep login"
          danger
          busy={busy}
          onConfirm={() => void onRemoveLogin()}
          onCancel={() => setRemoveUser(null)}
        >
          <p style={{ margin: 0 }}>
            They are signed out on every device and can no longer sign in. They stay on the team
            for attendance, salary and payroll. You can give a login again later.
          </p>
        </ConfirmSheet>
      ) : null}
    </>
  );
}

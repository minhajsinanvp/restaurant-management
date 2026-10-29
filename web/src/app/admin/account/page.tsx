"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { ManagerPinSettings } from "@/components/ManagerPinSettings";
import { api, ApiError } from "@/lib/admin/api";
import { getSession, setSession } from "@/lib/admin/session";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";

type PasswordResult = {
  token: string;
  user: { id: string; email: string; role: string };
};

export default function AccountPage() {
  const router = useRouter();
  const session = useAdminSession();
  // Back to the floor plan only while Tables is on; else the always-on dashboard.
  const tablesOn = useTenantFeatures(session.ready && !!session.token).has("tables.floor");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (newPassword !== confirm) {
      setError("New password and confirm do not match");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<PasswordResult>("/auth/password/", {
        method: "POST",
        body: {
          current_password: currentPassword,
          new_password: newPassword,
        },
      });
      const slug = getSession().slug;
      if (slug) setSession(slug, data.token, data.user);
      setCurrentPassword("");
      setNewPassword("");
      setConfirm("");
      setNote("Password updated. Still signed in.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Change failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <section className="panel admin-settings-section">
        <h2>Password & security</h2>
        <p className="muted">
          Change your login password. Other devices signed in as you will need to
          log in again.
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
        <form onSubmit={onSubmit}>
          <div className="field">
            <label htmlFor="current">Current password</label>
            <input
              id="current"
              type="password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
              autoComplete="current-password"
            />
          </div>
          <div className="field">
            <label htmlFor="new">New password</label>
            <input
              id="new"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              minLength={8}
              required
              autoComplete="new-password"
            />
          </div>
          <div className="field">
            <label htmlFor="confirm">Confirm new</label>
            <input
              id="confirm"
              type="password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              minLength={8}
              required
              autoComplete="new-password"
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
            {tablesOn ? (
              <AdminActionLink href="/admin/tables" icon="back" label="Back to tables" />
            ) : (
              <AdminActionLink href="/admin/dashboard" icon="back" label="Back to dashboard" />
            )}
          </div>
        </form>
      </section>
      <ManagerPinSettings
        api={api}
        role={session.user?.role}
        className="panel admin-settings-section"
      />
    </>
  );
}

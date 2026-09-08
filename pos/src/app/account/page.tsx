"use client";

import Image from "next/image";
import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { OfflineBanner } from "@/components/OfflineBanner";
import { api, ApiError } from "@/lib/api";
import { brand } from "@/lib/brand";
import { getSession, setSession } from "@/lib/session";
import { usePosSession } from "@/lib/usePosSession";

type PasswordResult = {
  token: string;
  user: { id: string; email: string; role: string };
};

export default function AccountPage() {
  const router = useRouter();
  const session = usePosSession();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) router.replace("/login");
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
    <div className="app-shell">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>
              Account · {session.ready ? session.user?.email || "—" : "…"}
            </span>
          </div>
        </div>
        <Link className="btn btn-ghost" href="/floor">
          Back to floor
        </Link>
      </header>
      <main className="main">
        <section className="panel" style={{ maxWidth: 420 }}>
          <h1>Change password</h1>
          <p className="muted">
            Other devices signed in as you will need to log in again.
          </p>
          {error ? <div className="error">{error}</div> : null}
          {note ? (
            <div
              className="panel"
              style={{
                marginBottom: "1rem",
                background: "#dff3ec",
                color: "var(--mint)",
              }}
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
            <button className="btn btn-primary" type="submit" disabled={busy}>
              Save password
            </button>
          </form>
        </section>
      </main>
    </div>
  );
}

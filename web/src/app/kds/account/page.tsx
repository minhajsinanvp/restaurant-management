"use client";

import Image from "next/image";
import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { api, ApiError } from "@/lib/kds/api";
import { brand } from "@/lib/kds/brand";
import { staffLabel } from "@/lib/staffLabel";
import { getSession, setSession } from "@/lib/kds/session";
import { useKdsSession } from "@/lib/kds/useKdsSession";

type PasswordResult = {
  token: string;
  user: { id: string; email: string; role: string };
};

export default function AccountPage() {
  const router = useRouter();
  const session = useKdsSession();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) router.replace("/kds/login");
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
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <Image src={brand.logoSrc} alt="" width={34} height={34} />
          <div>
            <strong>KDS</strong>
            <span>Account · {session.ready ? staffLabel(session.user) : "…"}</span>
          </div>
        </div>
        <Link className="btn-ghost btn" href="/kds/board">
          Back to board
        </Link>
      </header>
      <main className="main">
        <section className="ticket" style={{ maxWidth: 420 }}>
          <h1 style={{ marginTop: 0 }}>Change password</h1>
          <p style={{ opacity: 0.7 }}>
            Other devices signed in as you will need to log in again.
          </p>
          {error ? <div className="error">{error}</div> : null}
          {note ? <div style={{ marginBottom: "1rem", color: "var(--mint, #2a9d8f)" }}>{note}</div> : null}
          <form onSubmit={onSubmit}>
            <label htmlFor="current">Current password</label>
            <input
              id="current"
              type="password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
              autoComplete="current-password"
              style={{ display: "block", width: "100%", marginBottom: "0.75rem" }}
            />
            <label htmlFor="new">New password</label>
            <input
              id="new"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              minLength={8}
              required
              autoComplete="new-password"
              style={{ display: "block", width: "100%", marginBottom: "0.75rem" }}
            />
            <label htmlFor="confirm">Confirm new</label>
            <input
              id="confirm"
              type="password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              minLength={8}
              required
              autoComplete="new-password"
              style={{ display: "block", width: "100%", marginBottom: "0.75rem" }}
            />
            <button className="btn" type="submit" disabled={busy}>
              Save password
            </button>
          </form>
        </section>
      </main>
    </div>
  );
}

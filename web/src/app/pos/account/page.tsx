"use client";

import Image from "next/image";
import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { ManagerPinSettings } from "@/components/ManagerPinSettings";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { formatDateTime } from "@/lib/datetime";
import { staffLabel } from "@/lib/staffLabel";
import { getSession, setSession } from "@/lib/pos/session";
import { usePosSession } from "@/lib/pos/usePosSession";
import {
  canUseAdminSurface,
  openAdminFromPos,
} from "@/lib/surfaceHandoff";

type PasswordResult = {
  token: string;
  user: { id: string; email: string; role: string };
};

type StaffShift = {
  id: string;
  clocked_in_at: string;
  clocked_out_at: string | null;
  is_open: boolean;
  duration_seconds: number | null;
  note: string;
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
  const [shift, setShift] = useState<StaffShift | null>(null);
  const [shiftNote, setShiftNote] = useState("");

  const loadShift = useCallback(async () => {
    try {
      const data = await api<StaffShift | null>("/shifts/me/");
      setShift(data);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      /* non-fatal on account page */
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/pos/login");
      return;
    }
    void loadShift();
  }, [loadShift, router, session.ready, session.token]);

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

  async function doClockIn() {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<StaffShift>("/shifts/clock-in/", {
        method: "POST",
        body: { note: shiftNote.trim() },
      });
      setShift(data);
      setShiftNote("");
      setNote("Clocked in — shift started");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Clock in failed");
    } finally {
      setBusy(false);
    }
  }

  async function doClockOut() {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<StaffShift>("/shifts/clock-out/", {
        method: "POST",
        body: { note: shiftNote.trim() },
      });
      setShift(null);
      setShiftNote("");
      const mins =
        data.duration_seconds != null
          ? Math.round(data.duration_seconds / 60)
          : null;
      setNote(
        mins != null
          ? `Clocked out — ${mins} min on shift`
          : "Clocked out",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Clock out failed");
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
              Account · {session.ready ? staffLabel(session.user) : "…"}
            </span>
          </div>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          {session.ready && canUseAdminSurface(session.user?.role) ? (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                const s = getSession();
                if (!s.slug || !s.token || !s.user) return;
                openAdminFromPos({
                  slug: s.slug,
                  token: s.token,
                  user: s.user,
                  branchId: s.branchId,
                });
              }}
              title="Open Admin in a new tab"
            >
              Admin
            </button>
          ) : null}
          <Link className="btn btn-ghost" href="/pos/floor">
            Back to floor
          </Link>
        </div>
      </header>
      <main className="main" style={{ display: "grid", gap: "1rem" }}>
        <section className="panel" style={{ maxWidth: 420 }}>
          <h1>Shift</h1>
          <p className="muted">Clock in when you start · clock out when you leave.</p>
          {shift ? (
            <p>
              <strong>On duty</strong>
              <span className="muted"> since {formatDateTime(shift.clocked_in_at)}</span>
            </p>
          ) : (
            <p className="muted">Not clocked in</p>
          )}
          <div className="field">
            <label htmlFor="shift-note">Note (optional)</label>
            <input
              id="shift-note"
              value={shiftNote}
              onChange={(e) => setShiftNote(e.target.value)}
              placeholder="Opening / closing…"
              disabled={busy}
            />
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            {!shift ? (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() => void doClockIn()}
              >
                Clock in
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy}
                onClick={() => void doClockOut()}
              >
                Clock out
              </button>
            )}
          </div>
        </section>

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

        <ManagerPinSettings
          api={api}
          role={session.ready ? session.user?.role : null}
          style={{ maxWidth: 420 }}
          headingLevel={1}
        />
      </main>
    </div>
  );
}

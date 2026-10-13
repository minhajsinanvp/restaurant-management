"use client";

import { FormEvent, useEffect, useId, useState, type CSSProperties } from "react";

import { ApiError } from "@/lib/apiCore";

type ApiFn = <T>(
  path: string,
  opts?: { method?: string; body?: unknown },
) => Promise<T>;

type MeResponse = { user: { role: string; has_manager_pin?: boolean } };

/**
 * Owner/manager sets the approval PIN used to OK voids, discounts, refunds…
 * (`POST /auth/manager-pin/`, docs/v2/types/manager-approval.md). Renders nothing for
 * other roles. Pass the surface's api client (`lib/pos/api` or `lib/admin/api`).
 */
export function ManagerPinSettings({
  api,
  role,
  className = "panel",
  style,
  headingLevel = 2,
}: {
  api: ApiFn;
  role: string | null | undefined;
  className?: string;
  style?: CSSProperties;
  headingLevel?: 1 | 2;
}) {
  const ids = { pin: useId(), confirm: useId(), pw: useId() };
  const [hasPin, setHasPin] = useState<boolean | null>(null);
  const [pin, setPin] = useState("");
  const [confirm, setConfirm] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const isManager = role === "owner" || role === "manager";

  useEffect(() => {
    if (!isManager) return;
    let alive = true;
    api<MeResponse>("/auth/me/")
      .then((me) => {
        if (alive) setHasPin(Boolean(me.user?.has_manager_pin));
      })
      .catch(() => {
        if (alive) setHasPin(null);
      });
    return () => {
      alive = false;
    };
  }, [api, isManager]);

  if (!isManager) return null;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNote(null);
    if (!/^\d{4,6}$/.test(pin)) {
      setError("PIN must be 4 to 6 digits.");
      return;
    }
    if (pin !== confirm) {
      setError("PIN and confirm do not match.");
      return;
    }
    setBusy(true);
    try {
      await api<{ pin_set: boolean }>("/auth/manager-pin/", {
        method: "POST",
        body: { pin, current_password: password },
      });
      setHasPin(true);
      setPin("");
      setConfirm("");
      setPassword("");
      setNote("Approval PIN saved. Use it to approve voids, discounts and refunds on any till.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save PIN");
    } finally {
      setBusy(false);
    }
  }

  const Heading = headingLevel === 1 ? "h1" : "h2";

  return (
    <section className={className} style={style}>
      <Heading>Manager approval PIN</Heading>
      <p className="muted">
        Staff ask you to type this PIN on their till to approve voids after kitchen,
        cancellations, discounts, refunds and cash variances.{" "}
        {hasPin === true ? <strong>PIN is set.</strong> : hasPin === false ? <strong>No PIN set yet.</strong> : null}
      </p>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {note ? (
        <div className="panel" role="status" style={{ marginBottom: "1rem", background: "#dff3ec", color: "#2a6f5f" }}>
          {note}
        </div>
      ) : null}
      <form onSubmit={onSubmit}>
        <div className="field">
          <label htmlFor={ids.pin}>{hasPin ? "New PIN" : "PIN"} (4–6 digits)</label>
          <input
            id={ids.pin}
            type="password"
            inputMode="numeric"
            pattern="\d{4,6}"
            maxLength={6}
            autoComplete="off"
            value={pin}
            onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
            required
          />
        </div>
        <div className="field">
          <label htmlFor={ids.confirm}>Confirm PIN</label>
          <input
            id={ids.confirm}
            type="password"
            inputMode="numeric"
            maxLength={6}
            autoComplete="off"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value.replace(/\D/g, ""))}
            required
          />
        </div>
        <div className="field">
          <label htmlFor={ids.pw}>Your login password</label>
          <input
            id={ids.pw}
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        <button type="submit" className="btn btn-primary" disabled={busy} style={{ minHeight: 44 }}>
          {busy ? "Saving…" : hasPin ? "Change PIN" : "Set PIN"}
        </button>
      </form>
    </section>
  );
}

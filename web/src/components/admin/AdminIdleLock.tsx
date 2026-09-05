"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, getSessionUser, login, logout } from "@/lib/api";

/**
 * Locks the admin web UI after idle_lock_minutes (set by superadmin).
 * Unlock with manager PIN, or shop admin password.
 */
export function AdminIdleLock({ children }: { children: React.ReactNode }) {
  const [idleMinutes, setIdleMinutes] = useState(10);
  const [locked, setLocked] = useState(false);
  const [mode, setMode] = useState<"pin" | "password">("pin");
  const [pin, setPin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [managerPinSet, setManagerPinSet] = useState(false);

  const lastActive = useRef(Date.now());
  const idleRef = useRef(10);
  const lockedRef = useRef(false);

  const touch = useCallback(() => {
    lastActive.current = Date.now();
  }, []);

  const loadSettings = useCallback(() => {
    apiFetch<{ idle_lock_minutes?: number; manager_pin_set?: boolean }>("/settings")
      .then((s) => {
        const mins = Math.max(1, Number(s.idle_lock_minutes) || 10);
        idleRef.current = mins;
        setIdleMinutes(mins);
        setManagerPinSet(Boolean(s.manager_pin_set));
        setMode(s.manager_pin_set ? "pin" : "password");
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  useEffect(() => {
    lockedRef.current = locked;
  }, [locked]);

  useEffect(() => {
    const onActivity = () => {
      if (!lockedRef.current) touch();
    };
    const events = ["pointerdown", "keydown", "mousemove", "scroll", "touchstart"] as const;
    for (const ev of events) {
      window.addEventListener(ev, onActivity, { passive: true });
    }
    const onVis = () => {
      if (document.visibilityState === "visible") {
        loadSettings();
        if (!lockedRef.current) touch();
      }
    };
    document.addEventListener("visibilitychange", onVis);

    const id = window.setInterval(() => {
      if (lockedRef.current) return;
      const limitMs = idleRef.current * 60 * 1000;
      if (Date.now() - lastActive.current >= limitMs) {
        setLocked(true);
        setPin("");
        setPassword("");
        setError("");
      }
    }, 1000);

    return () => {
      for (const ev of events) window.removeEventListener(ev, onActivity);
      document.removeEventListener("visibilitychange", onVis);
      window.clearInterval(id);
    };
  }, [touch, loadSettings]);

  async function unlock(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "pin") {
        if (pin.length !== 4) {
          setError("Enter 4-digit manager PIN");
          return;
        }
        await apiFetch("/auth/verify-manager-pin", {
          method: "POST",
          body: JSON.stringify({ pin }),
        });
      } else {
        const user = getSessionUser();
        if (!user?.username) {
          logout();
          return;
        }
        if (!password.trim()) {
          setError("Enter your password");
          return;
        }
        await login(user.username, password);
      }
      setLocked(false);
      setPin("");
      setPassword("");
      touch();
      loadSettings();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unlock failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {children}
      {locked ? (
        <div className="admin-idle-lock" role="dialog" aria-modal="true" aria-label="Session locked">
          <form className="admin-idle-lock-card" onSubmit={unlock}>
            <span className="material-symbols-outlined admin-idle-lock-icon">lock</span>
            <h2>Session locked</h2>
            <p>
              Idle for {idleMinutes} min. Unlock to continue — open screens stay as they were.
            </p>
            {managerPinSet ? (
              <div className="admin-idle-lock-modes" role="group" aria-label="Unlock method">
                <button
                  type="button"
                  className={mode === "pin" ? "is-active" : ""}
                  onClick={() => {
                    setMode("pin");
                    setError("");
                  }}
                >
                  Manager PIN
                </button>
                <button
                  type="button"
                  className={mode === "password" ? "is-active" : ""}
                  onClick={() => {
                    setMode("password");
                    setError("");
                  }}
                >
                  Password
                </button>
              </div>
            ) : null}
            {mode === "pin" ? (
              <input
                className="admin-idle-lock-input"
                type="password"
                inputMode="numeric"
                maxLength={4}
                autoComplete="one-time-code"
                placeholder="••••"
                value={pin}
                onChange={(ev) => setPin(ev.target.value.replace(/\D/g, "").slice(0, 4))}
                autoFocus
              />
            ) : (
              <input
                className="admin-idle-lock-input admin-idle-lock-input-pw"
                type="password"
                autoComplete="current-password"
                placeholder="Your password"
                value={password}
                onChange={(ev) => setPassword(ev.target.value)}
                autoFocus
              />
            )}
            {error ? <p className="admin-idle-lock-error">{error}</p> : null}
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "…" : "Unlock"}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => logout()}>
              Log out
            </button>
          </form>
        </div>
      ) : null}
    </>
  );
}

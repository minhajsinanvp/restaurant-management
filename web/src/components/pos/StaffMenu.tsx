"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { SignOutWarning } from "@/components/pos/SignOutWarning";
import { api, ApiError } from "@/lib/pos/api";
import { getSession } from "@/lib/pos/session";
import { signOutPos, unsyncedJobs, type UnsyncedJobs } from "@/lib/pos/signOut";
import { canUseAdminSurface, openAdminFromPos } from "@/lib/surfaceHandoff";

/**
 * The staff name in Quick bill's top bar as a menu (quick-bill.md § Open tickets and the name
 * menu): **Clock in / Clock out**, **Admin** (owner / manager, new tab), **Account**, **Sign
 * out** — what a counter shop otherwise only reached through the Floor page. Opens downwards;
 * Esc or a tap outside closes it. Clock in / out only with the shop's Shifts switch on
 * (`shifts`): `/shifts/*` is not asked otherwise.
 */
export function StaffMenu({
  name,
  role,
  shifts = true,
  expenses = false,
  onNote,
  onError,
}: {
  name: string;
  role: string | null;
  /** The Shifts switch (`staff.shifts`) is on: show Clock in / out. */
  shifts?: boolean;
  /** The Expenses switch (`expenses.book`) is on and this role may bill: show Expenses (expenses.md § Web). */
  expenses?: boolean;
  /** "Clocked in" / "Clocked out". */
  onNote: (message: string) => void;
  onError: (message: string) => void;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  /** null until `/shifts/me/` answers (the Clock item waits for it). */
  const [onDuty, setOnDuty] = useState<boolean | null>(null);
  const [shiftBusy, setShiftBusy] = useState(false);
  const [warn, setWarn] = useState<UnsyncedJobs | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const listId = useId();

  useEffect(() => {
    if (!shifts) {
      setOnDuty(null);
      return;
    }
    let live = true;
    api<{ id: string } | null>("/shifts/me/")
      .then((shift) => {
        if (live) setOnDuty(Boolean(shift));
      })
      .catch(() => {
        if (live) setOnDuty(null);
      });
    return () => {
      live = false;
    };
  }, [shifts]);

  useEffect(() => {
    if (!open) return;
    function onDown(e: PointerEvent) {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
      }
    }
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  async function toggleShift() {
    if (shiftBusy || onDuty === null) return;
    setShiftBusy(true);
    try {
      await api(onDuty ? "/shifts/clock-out/" : "/shifts/clock-in/", { method: "POST", body: {} });
      onNote(onDuty ? "Clocked out" : "Clocked in");
      setOnDuty(!onDuty);
      setOpen(false);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "Shift update failed");
    } finally {
      setShiftBusy(false);
    }
  }

  async function signOut() {
    setWarn(null);
    await signOutPos();
    router.replace("/pos/login");
  }

  async function requestSignOut() {
    setOpen(false);
    const jobs = await unsyncedJobs();
    if (jobs) {
      setWarn(jobs);
      return;
    }
    await signOut();
  }

  function openAdmin() {
    const s = getSession();
    setOpen(false);
    if (!s.slug || !s.token || !s.user) return;
    openAdminFromPos({ slug: s.slug, token: s.token, user: s.user, branchId: s.branchId });
  }

  return (
    <div className="staff-menu" ref={wrapRef}>
      <button
        type="button"
        className={`btn btn-ghost staff-menu__btn${open ? " is-active" : ""}`}
        aria-expanded={open}
        aria-controls={listId}
        aria-label={shifts ? `${name}: shift, account and sign out` : `${name}: account and sign out`}
        onClick={() => setOpen((v) => !v)}
      >
        {shifts && onDuty ? <span className="staff-menu__duty" aria-hidden="true" /> : null}
        {name} <span aria-hidden="true">▾</span>
      </button>
      {open ? (
        <div className="staff-menu__pop" id={listId} role="region" aria-label={`${name} menu`}>
          {shifts && onDuty !== null ? (
            <button type="button" className="qr-more__item" disabled={shiftBusy} onClick={() => void toggleShift()}>
              <strong>{shiftBusy ? "Saving…" : onDuty ? "Clock out" : "Clock in"}</strong>
              <small>{onDuty ? "End your shift" : "Start your shift"}</small>
            </button>
          ) : null}
          {expenses ? (
            <Link className="qr-more__item" href="/pos/expenses" onClick={() => setOpen(false)}>
              <strong>Expenses</strong>
              <small>Pay out chicken, gas… with a voucher</small>
            </Link>
          ) : null}
          {canUseAdminSurface(role) ? (
            <button type="button" className="qr-more__item" onClick={openAdmin}>
              <strong>Admin</strong>
              <small>Opens in a new tab</small>
            </button>
          ) : null}
          <Link className="qr-more__item" href="/pos/account" onClick={() => setOpen(false)}>
            <strong>Account</strong>
            <small>Change your password</small>
          </Link>
          <button type="button" className="qr-more__item" onClick={() => void requestSignOut()}>
            <strong>Sign out</strong>
            <small>Back to the login screen</small>
          </button>
        </div>
      ) : null}
      {warn ? <SignOutWarning jobs={warn} onConfirm={() => void signOut()} onCancel={() => setWarn(null)} /> : null}
    </div>
  );
}

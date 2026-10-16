"use client";

import { useCallback, useEffect, useState } from "react";

import { ReasonSheet } from "@/components/pos/ReasonSheet";
import { api as adminApi } from "@/lib/admin/api";
import { ApiError, isManagerApprovalRequired } from "@/lib/apiCore";
import { APPROVAL_HEADER, isApprovalCancelled, promptManagerApproval } from "@/lib/managerApproval";
import type { PrintSettings } from "@/lib/printing";
import { api as posApi } from "@/lib/pos/api";
import { getSession } from "@/lib/pos/session";

/** Preset "no sale" reasons (server requires ≥ 3 characters, keeps 120). */
export const DRAWER_REASONS = [
  "Change for guest",
  "Count float",
  "Wrong change given",
  "Cash pickup",
  "Check drawer",
];

type DrawerOpenResult = { print_job_id: string; status: string; reason: string };

type CallOpts = { method?: string; body?: unknown; headers?: Record<string, string> };

function request<T>(client: "pos" | "admin", path: string, opts: CallOpts = {}): Promise<T> {
  return client === "admin" ? adminApi<T>(path, opts) : posApi<T>(path, opts);
}

type Props = {
  /** Button classes (defaults to the POS ghost button). */
  className?: string;
  label?: string;
  /** Hide the button when the cash drawer is off for this branch (default true). */
  hideWhenDisabled?: boolean;
  /** Which API client / session to use. Default "pos". */
  client?: "pos" | "admin";
  /** Called after the kick is queued. */
  onOpened?: (result: DrawerOpenResult) => void;
};

/**
 * "Open drawer" (no sale) — contract: docs/v2/types/print-jobs.md (`POST /print-jobs/drawer/open/`).
 *
 * Self-contained: checks `GET /print-jobs/settings/` (drawer on for this branch?), asks for a
 * reason (ReasonSheet), calls the endpoint, and on 403 `manager_approval_required` opens the
 * manager PIN keypad (`open_drawer`) and retries once. The server writes AuditLog
 * `cash_drawer.open` and queues a `drawer_kick` for the receipt printer's agent.
 *
 *   <OpenDrawerButton />                       // POS top bar / day screen
 *   <OpenDrawerButton className="btn" client="admin" hideWhenDisabled={false} />
 */
export function OpenDrawerButton({
  className = "btn btn-ghost",
  label = "Open drawer",
  hideWhenDisabled = true,
  client = "pos",
  onOpened,
}: Props) {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const prefs = await request<PrintSettings>(client, "/print-jobs/settings/");
      const branchId = client === "pos" ? getSession().branchId : null;
      const row =
        prefs.branches.find((b) => b.branch_id === branchId) ||
        prefs.branches.find((b) => b.is_default) ||
        prefs.branches[0];
      setEnabled(Boolean(row?.cash_drawer_enabled));
    } catch {
      setEnabled(null); // unknown (offline / old server): leave the decision to the server
    }
  }, [client]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!notice) return;
    const id = window.setTimeout(() => setNotice(null), 4000);
    return () => window.clearTimeout(id);
  }, [notice]);

  async function open(reason: string) {
    const body = { reason: reason.slice(0, 120) };
    const send = (headers: Record<string, string>) =>
      request<DrawerOpenResult>(client, "/print-jobs/drawer/open/", { method: "POST", body, headers });
    setBusy(true);
    setError(null);
    try {
      let result: DrawerOpenResult;
      try {
        result = await send({});
      } catch (err) {
        if (!isManagerApprovalRequired(err)) throw err;
        const approval = await promptManagerApproval("open_drawer", {
          client,
          title: "Manager approval: open cash drawer",
          description: `No sale · ${body.reason}`,
        });
        result = await send({ [APPROVAL_HEADER]: approval.approval_token });
      }
      setAsking(false);
      setNotice("Drawer kick sent to the receipt printer.");
      onOpened?.(result);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      if (err instanceof ApiError && err.code === "cash_drawer_disabled") {
        setEnabled(false);
      }
      setError(err instanceof ApiError ? err.message : "Could not open the drawer.");
    } finally {
      setBusy(false);
    }
  }

  if (hideWhenDisabled && enabled === false) return null;

  return (
    <>
      <button
        type="button"
        className={className}
        onClick={() => {
          setError(null);
          setAsking(true);
        }}
        disabled={busy}
        aria-haspopup="dialog"
        style={{ minHeight: 48 }}
      >
        {label}
      </button>
      <span role="status" aria-live="polite" style={{ marginLeft: "0.5rem", fontSize: "0.85rem" }}>
        {notice || ""}
      </span>
      {asking ? (
        <ReasonSheet
          title="Open cash drawer (no sale)"
          reasons={DRAWER_REASONS}
          confirmLabel="Open drawer"
          busy={busy}
          error={error}
          onConfirm={(reason) => void open(reason)}
          onCancel={() => {
            if (!busy) setAsking(false);
          }}
        >
          A manager PIN is needed unless you are a manager. Every open is logged with your
          reason.
        </ReasonSheet>
      ) : null}
    </>
  );
}

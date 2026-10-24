"use client";

import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import type { UnsyncedJobs } from "@/lib/pos/signOut";

/** "Changes not synced yet" before signing out with queued jobs on the device. */
export function SignOutWarning({
  jobs,
  onConfirm,
  onCancel,
}: {
  jobs: UnsyncedJobs;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <ConfirmSheet
      title="Changes not synced yet"
      confirmLabel="Sign out anyway"
      cancelLabel="Stay signed in"
      onCancel={onCancel}
      onConfirm={onConfirm}
    >
      <p style={{ marginTop: 0 }}>
        You have <strong>{jobs.total}</strong> change(s) waiting to sync
        {jobs.money > 0 ? (
          <>
            , including <strong>{jobs.money}</strong> bill/payment change(s)
          </>
        ) : null}
        .
      </p>
      <p style={{ marginBottom: 0 }}>
        They stay safely on this device, but they will only sync when <strong>you</strong> sign in
        again here. Best: stay signed in until the device is back online and the queue is empty.
      </p>
    </ConfirmSheet>
  );
}

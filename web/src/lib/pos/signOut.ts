/**
 * POS sign out, shared by Floor and Quick bill's name menu. Queued (offline) jobs stay on the
 * device, scoped to this user: they sync the next time the same user signs in here, never
 * under another login — so staff are warned first when anything is still waiting.
 */
import { api } from "@/lib/pos/api";
import { isMoneyJob, listOutboxJobs } from "@/lib/pos/offline/outbox";
import { clearSession } from "@/lib/pos/session";

export type UnsyncedJobs = { total: number; money: number };

/** Jobs still waiting to sync on this device, or null when there are none. */
export async function unsyncedJobs(): Promise<UnsyncedJobs | null> {
  const jobs = await listOutboxJobs().catch(() => []);
  if (jobs.length === 0) return null;
  return { total: jobs.length, money: jobs.filter((j) => isMoneyJob(j.kind)).length };
}

/** End the session on the server (best effort) and on the device. The caller goes to login. */
export async function signOutPos(): Promise<void> {
  try {
    await api("/auth/logout/", { method: "POST" });
  } catch {
    /* ignore: the device session is cleared anyway */
  }
  clearSession();
}

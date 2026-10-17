"use client";

import { useCallback, useEffect, useState } from "react";

import type { OutboxRow } from "@/lib/pos/offline/db";
import {
  dismissOutbox,
  flushOutbox,
  listOutboxJobs,
  othersPendingCount,
  pendingCount,
  retryAllFailed,
  retryOutbox,
} from "@/lib/pos/offline/outbox";
import { waitingMap } from "@/lib/pos/offline/scopes";

export function useOfflineStatus() {
  const [online, setOnline] = useState(true);
  const [queued, setQueued] = useState(0);
  /** Unsynced jobs from other staff on this shared device (not flushed now). */
  const [othersQueued, setOthersQueued] = useState(0);
  const [syncing, setSyncing] = useState(false);
  const [jobs, setJobs] = useState<OutboxRow[]>([]);
  /** Pending job id → id of the earlier job it waits for (same order/bill/table). */
  const [waiting, setWaiting] = useState<Map<number, number>>(() => new Map());

  const refresh = useCallback(async () => {
    setQueued(await pendingCount());
    setOthersQueued(await othersPendingCount());
    const list = await listOutboxJobs();
    setJobs(list);
    setWaiting(waitingMap(list));
  }, []);

  /** `force` skips the retry backoff (back online / Sync now / Retry). */
  const runFlush = useCallback(
    async (force = false) => {
      if (typeof navigator !== "undefined" && !navigator.onLine) return;
      // Empty queue: skip, or `syncing` flashes the banner in and out on every 8 s tick.
      if ((await pendingCount()) === 0) return;
      setSyncing(true);
      try {
        await flushOutbox({ force });
        await refresh();
      } finally {
        setSyncing(false);
      }
    },
    [refresh],
  );

  const retryJob = useCallback(
    async (id: number) => {
      await retryOutbox(id);
      await refresh();
      await runFlush();
    },
    [refresh, runFlush],
  );

  const dismissJob = useCallback(
    async (id: number) => {
      await dismissOutbox(id);
      await refresh();
    },
    [refresh],
  );

  const retryFailed = useCallback(async () => {
    await retryAllFailed();
    await refresh();
    await runFlush();
  }, [refresh, runFlush]);

  useEffect(() => {
    setOnline(typeof navigator === "undefined" ? true : navigator.onLine);
    void refresh();

    const onOnline = () => {
      setOnline(true);
      // Jobs that failed only because the device was offline go now, not after backoff.
      void runFlush(true);
    };
    const onOffline = () => setOnline(false);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    const t = window.setInterval(() => {
      void refresh();
      if (navigator.onLine) void runFlush();
    }, 8000);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      window.clearInterval(t);
    };
  }, [refresh, runFlush]);

  return {
    online,
    queued,
    othersQueued,
    syncing,
    jobs,
    waiting,
    refresh,
    runFlush,
    retryJob,
    dismissJob,
    retryFailed,
  };
}

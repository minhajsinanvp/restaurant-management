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

export function useOfflineStatus() {
  const [online, setOnline] = useState(true);
  const [queued, setQueued] = useState(0);
  /** Unsynced jobs from other staff on this shared device (not flushed now). */
  const [othersQueued, setOthersQueued] = useState(0);
  const [syncing, setSyncing] = useState(false);
  const [jobs, setJobs] = useState<OutboxRow[]>([]);

  const refresh = useCallback(async () => {
    setQueued(await pendingCount());
    setOthersQueued(await othersPendingCount());
    setJobs(await listOutboxJobs());
  }, []);

  const runFlush = useCallback(async () => {
    if (typeof navigator !== "undefined" && !navigator.onLine) return;
    setSyncing(true);
    try {
      await flushOutbox();
      await refresh();
    } finally {
      setSyncing(false);
    }
  }, [refresh]);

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
      void runFlush();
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
    refresh,
    runFlush,
    retryJob,
    dismissJob,
    retryFailed,
  };
}

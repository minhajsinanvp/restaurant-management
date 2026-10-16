"use client";

import { useEffect, useState } from "react";

import { followSessionAcrossTabs } from "@/lib/sessionSync";

import { getOpsSession, type OpsUser } from "./ops-session";

export function useOpsSession(): {
  token: string | null;
  user: OpsUser | null;
  ready: boolean;
} {
  const [session, setSession] = useState({
    token: null as string | null,
    user: null as OpsUser | null,
    ready: false,
  });

  useEffect(() => {
    const s = getOpsSession();
    setSession({ ...s, ready: true });
    // A handoff / sign-out in another tab replaces the stored session (sessionSync.ts).
    return followSessionAcrossTabs("meelmate.ops.", s, getOpsSession, (next) =>
      setSession({ ...next, ready: true }),
      "/superadmin",
    );
  }, []);

  return session;
}

"use client";

import { useEffect, useState } from "react";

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
  }, []);

  return session;
}

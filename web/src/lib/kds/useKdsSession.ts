"use client";

import { useEffect, useState } from "react";

import { followSessionAcrossTabs } from "@/lib/sessionSync";

import { getSession, type KdsUser } from "./session";

export function useKdsSession() {
  const [session, setSession] = useState({
    slug: null as string | null,
    token: null as string | null,
    user: null as KdsUser | null,
    ready: false,
  });

  useEffect(() => {
    const s = getSession();
    setSession({ ...s, ready: true });
    // A handoff / sign-out in another tab replaces the stored session (sessionSync.ts).
    return followSessionAcrossTabs("meelmate.kds.", s, getSession, (next) =>
      setSession({ ...next, ready: true }),
      "/kds",
    );
  }, []);

  return session;
}

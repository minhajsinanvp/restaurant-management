"use client";

import { useEffect, useState } from "react";

import { followSessionAcrossTabs } from "@/lib/sessionSync";

import { getSession, type PosUser } from "./session";

export type PosSession = {
  slug: string | null;
  token: string | null;
  user: PosUser | null;
  ready: boolean;
};

/** localStorage session — null until client mount (avoids hydration mismatch). */
export function usePosSession(): PosSession {
  const [session, setSession] = useState<PosSession>({
    slug: null,
    token: null,
    user: null,
    ready: false,
  });

  useEffect(() => {
    const s = getSession();
    setSession({ ...s, ready: true });
    // A handoff / sign-out in another tab replaces the stored session (sessionSync.ts).
    return followSessionAcrossTabs("meelmate.pos.", s, getSession, (next) =>
      setSession({ ...next, ready: true }),
      "/pos",
    );
  }, []);

  return session;
}

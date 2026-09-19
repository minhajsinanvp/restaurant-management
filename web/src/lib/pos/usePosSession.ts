"use client";

import { useEffect, useState } from "react";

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
  }, []);

  return session;
}

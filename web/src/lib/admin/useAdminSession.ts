"use client";

import { useEffect, useState } from "react";

import { followSessionAcrossTabs } from "@/lib/sessionSync";

import { getSession, type AdminUser } from "./session";

export type AdminSession = {
  slug: string | null;
  token: string | null;
  user: AdminUser | null;
  ready: boolean;
};

export function useAdminSession(): AdminSession {
  const [session, setSession] = useState<AdminSession>({
    slug: null,
    token: null,
    user: null,
    ready: false,
  });

  useEffect(() => {
    const s = getSession();
    setSession({ ...s, ready: true });
    // A handoff / sign-out in another tab replaces the stored session (sessionSync.ts).
    return followSessionAcrossTabs("meelmate.admin.", s, getSession, (next) =>
      setSession({ ...next, ready: true }),
      "/admin",
    );
  }, []);

  return session;
}

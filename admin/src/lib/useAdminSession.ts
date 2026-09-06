"use client";

import { useEffect, useState } from "react";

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
  }, []);

  return session;
}

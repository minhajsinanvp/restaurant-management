"use client";

import { useEffect, useState } from "react";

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
  }, []);

  return session;
}

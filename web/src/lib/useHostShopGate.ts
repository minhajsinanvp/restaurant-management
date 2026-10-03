"use client";

import { useEffect, useState } from "react";

import { resolveShop } from "@/lib/shopEnquiry";
import { tenantSlugFromHost } from "@/lib/tenantHost";

export type HostShopGate =
  | { status: "idle" }
  | { status: "checking"; slug: string }
  | {
      status: "exists";
      slug: string;
      name: string | null;
      features: string[];
    }
  | { status: "missing"; slug: string }
  | { status: "error"; slug: string; message: string };

/** On cafe subdomain: check whether the shop exists before showing login. */
export function useHostShopGate(): HostShopGate {
  const [gate, setGate] = useState<HostShopGate>({ status: "idle" });

  useEffect(() => {
    const slug = tenantSlugFromHost();
    if (!slug) {
      setGate({ status: "idle" });
      return;
    }
    let cancelled = false;
    setGate({ status: "checking", slug });
    void resolveShop(slug)
      .then((data) => {
        if (cancelled) return;
        if (data.exists) {
          setGate({
            status: "exists",
            slug: data.slug,
            name: data.name,
            features: data.features || [],
          });
        } else {
          setGate({ status: "missing", slug: data.slug || slug });
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setGate({
          status: "error",
          slug,
          message: err instanceof Error ? err.message : "Could not verify shop",
        });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return gate;
}

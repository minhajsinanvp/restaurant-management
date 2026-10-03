"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { AdminLoginLayout } from "@/components/admin/AdminLoginLayout";
import { ShopEnquiryForm } from "@/components/ShopEnquiryForm";
import { tenantSlugFromHost } from "@/lib/tenantHost";

/** Apex hub. Cafe hosts: middleware (+ client fallback) → `/admin/login`. */
export function HubLanding() {
  const router = useRouter();
  const [redirecting, setRedirecting] = useState(false);

  useEffect(() => {
    if (!tenantSlugFromHost()) return;
    setRedirecting(true);
    router.replace("/admin/login");
  }, [router]);

  if (redirecting) {
    return (
      <AdminLoginLayout product="hub" storyMode="simple">
        <div className="admin-login-form">
          <p className="login-intro muted">Opening shop login…</p>
        </div>
      </AdminLoginLayout>
    );
  }

  return (
    <AdminLoginLayout product="hub" storyMode="simple">
      <ShopEnquiryForm sourcePath="/" variant="hub" allowSlugEdit />
      <p className="login-switch">
        Already have a shop?{" "}
        <Link href="/admin/login">Log in with shop code</Link>
      </p>
    </AdminLoginLayout>
  );
}

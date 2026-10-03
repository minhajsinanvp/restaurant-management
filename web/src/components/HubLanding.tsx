"use client";

import Link from "next/link";

import { AdminLoginLayout } from "@/components/admin/AdminLoginLayout";
import { ShopEnquiryForm } from "@/components/ShopEnquiryForm";

export function HubLanding() {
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

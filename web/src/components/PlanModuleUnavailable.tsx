"use client";

import Link from "next/link";

import {
  AdminLoginLayout,
  type LoginProduct,
} from "@/components/admin/AdminLoginLayout";
import { AdminIcon } from "@/components/admin/AdminIcon";
import type { ModuleKey } from "@/lib/admin/planModules";
import { moduleLabel } from "@/lib/planGates";

export function PlanModuleUnavailable({
  product,
  feature,
}: {
  product: Exclude<LoginProduct, "hub" | "ops">;
  feature: ModuleKey;
}) {
  const label = moduleLabel(feature);
  return (
    <AdminLoginLayout product={product} storyMode="simple">
      <div className="admin-login-form">
        <div className="login-form-icon">
          <AdminIcon name="lock" width={24} height={24} />
        </div>
        <span className="login-form-kicker">PLAN MODULE</span>
        <h2>Not available for this shop.</h2>
        <p className="login-intro">
          <strong>{label}</strong> is not enabled on this shop&apos;s plan. Ask
          MeelMate ops to turn it on if you need it.
        </p>
        <Link className="btn login-submit" href="/admin/login">
          Shop admin login
          <AdminIcon name="arrow" />
        </Link>
      </div>
    </AdminLoginLayout>
  );
}

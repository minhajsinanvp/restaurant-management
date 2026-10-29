"use client";

import "@/styles/plan-module-off.css";

import Link from "next/link";

import {
  AdminLoginLayout,
  type LoginProduct,
} from "@/components/admin/AdminLoginLayout";
import { AdminIcon } from "@/components/admin/AdminIcon";
import type { ModuleKey } from "@/lib/admin/planModules";
import { moduleLabel } from "@/lib/planGates";

/**
 * "Not available for this shop" for a switched-off module (plan-modules.md § UI gating).
 *
 * - Default (`screen`): the whole app is off (POS billing, Kitchen screen) — a full sign-in
 *   style card with the shop admin login.
 * - `panel`: one page of a running app is off (Admin › Tables, POS Floor, a 403
 *   `feature_disabled` on an old open tab) — a card inside that app's frame with a way back.
 */
export function PlanModuleUnavailable({
  product,
  feature,
  layout = "screen",
  backHref,
  backLabel,
}: {
  product: Exclude<LoginProduct, "hub" | "ops">;
  feature: ModuleKey;
  layout?: "screen" | "panel";
  /** `panel` only: where the button goes (default: the shop admin dashboard). */
  backHref?: string;
  backLabel?: string;
}) {
  const label = moduleLabel(feature);
  if (layout === "panel") {
    return (
      <section className="panel plan-module-off" role="alert" aria-labelledby="plan-module-off-title">
        <p className="plan-module-off__kicker">Not on this shop&apos;s plan</p>
        <h2 id="plan-module-off-title">Not available for this shop.</h2>
        <p className="muted">
          <strong>{label}</strong> is turned off for this shop. Ask MeelMate support to turn it
          on if you need it.
        </p>
        <Link className="btn btn-primary" href={backHref ?? "/admin/dashboard"}>
          {backLabel ?? "Back to dashboard"}
        </Link>
      </section>
    );
  }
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

/** Jump between Admin ↔ POS with the same auth token (cafe staff). */

import {
  setBranchId as setAdminBranchId,
  setSession as setAdminSession,
  type AdminUser,
} from "@/lib/admin/session";
import {
  setBranchId as setPosBranchId,
  setSession as setPosSession,
  type PosUser,
} from "@/lib/pos/session";
import { redirectToTenantApp, type SessionHandoff } from "@/lib/tenantHost";

export function canUseAdminSurface(role: string | null | undefined): boolean {
  const r = (role || "").toLowerCase();
  return r === "owner" || r === "manager";
}

type SurfaceSession = {
  slug: string;
  token: string;
  user: { id: string; username?: string; email: string; role: string };
  branchId?: string | null;
};

function handoffPayload(session: SurfaceSession): SessionHandoff {
  return {
    slug: session.slug,
    token: session.token,
    user: session.user,
    branchId: session.branchId ?? null,
  };
}

/** Admin header → POS floor (new tab). */
export function openPosFromAdmin(session: SurfaceSession): void {
  const handoff = handoffPayload(session);
  if (
    redirectToTenantApp(session.slug, "/pos/login", handoff, { newTab: true })
  ) {
    return;
  }
  setPosSession(session.slug, session.token, session.user as PosUser);
  if (session.branchId) setPosBranchId(session.branchId);
  window.open("/pos/floor", "_blank", "noopener,noreferrer");
}

/** POS header → Admin home (new tab). Owner / manager only. */
export function openAdminFromPos(session: SurfaceSession): void {
  if (!canUseAdminSurface(session.user.role)) return;
  const handoff = handoffPayload(session);
  if (
    redirectToTenantApp(session.slug, "/admin/login", handoff, { newTab: true })
  ) {
    return;
  }
  setAdminSession(session.slug, session.token, session.user as AdminUser);
  if (session.branchId) setAdminBranchId(session.branchId);
  window.open("/admin/dashboard", "_blank", "noopener,noreferrer");
}

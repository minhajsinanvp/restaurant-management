/**
 * Jump between Admin ↔ POS for the signed-in staff member.
 *
 * Uses a one-time server code (`#mmcode=`, docs/v2/types/auth.md § Session
 * handoff) on the same origin and across cafe subdomains alike — the auth token
 * never goes in a URL, and the server re-checks the role for the target surface.
 */

import { createHandoffCode } from "@/lib/handoff";
import { canUseSurface, type StaffSurface } from "@/lib/roles";
import { handoffUrl, navigateToHandoff, tenantOrigin } from "@/lib/tenantHost";

export function canUseAdminSurface(role: string | null | undefined): boolean {
  return canUseSurface(role, "admin");
}

type SurfaceSession = {
  slug: string;
  token: string;
  user: { id: string; username?: string; email: string; role: string };
  branchId?: string | null;
};

const LOGIN_PATH: Record<StaffSurface, string> = {
  pos: "/pos/login",
  admin: "/admin/login",
  kds: "/kds/login",
};

/** Open `surface` in a new tab, signed in as the same user via a handoff code. */
export function openSurfaceInNewTab(session: SurfaceSession, surface: StaffSurface): void {
  if (!canUseSurface(session.user.role, surface)) return;
  // Open synchronously (popup blockers), then point it at the handoff URL.
  const tab = window.open("about:blank", "_blank");
  if (tab) tab.opener = null;
  const origin = tenantOrigin(session.slug) ?? window.location.origin;
  const loginPath = LOGIN_PATH[surface];
  createHandoffCode({
    slug: session.slug,
    token: session.token,
    surface,
    branchId: session.branchId ?? null,
  })
    .then((code) => {
      navigateToHandoff(handoffUrl(origin, loginPath, code, session.slug), {
        newTab: true,
        target: tab,
      });
    })
    .catch(() => {
      // Could not get a code (offline / expired session): plain sign-in page.
      navigateToHandoff(`${origin}${loginPath}`, { newTab: true, target: tab });
    });
}

/** Admin header → POS floor (new tab). */
export function openPosFromAdmin(session: SurfaceSession): void {
  openSurfaceInNewTab(session, "pos");
}

/** POS header → Admin home (new tab). Owner / manager only. */
export function openAdminFromPos(session: SurfaceSession): void {
  openSurfaceInNewTab(session, "admin");
}

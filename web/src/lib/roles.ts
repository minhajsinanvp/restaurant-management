/** Staff role helpers — mirror backend `User.Role` and its permission matrix. */

export type StaffRole = "owner" | "manager" | "cashier" | "waiter" | "kitchen" | "staff";

function norm(role: string | null | undefined): string {
  return (role || "").trim().toLowerCase();
}

/** Owner / manager: config (menu, stock, tax, staff, branches, tables, reports). */
export function isManagerRole(role: string | null | undefined): boolean {
  const r = norm(role);
  return r === "owner" || r === "manager";
}

/** Kitchen accounts may only use the KDS. */
export function isKitchenRole(role: string | null | undefined): boolean {
  return norm(role) === "kitchen";
}

export const KITCHEN_ONLY_KDS_MESSAGE =
  "Kitchen accounts can only use the Kitchen Display (KDS).";

export const ADMIN_MANAGER_ONLY_MESSAGE =
  "Admin is for owners and managers. Use the POS for orders and billing.";

export type StaffSurface = "pos" | "admin" | "kds";

/** Who may land on a surface — mirrors backend `apps.core.handoff.surface_allowed`. */
export function canUseSurface(role: string | null | undefined, surface: StaffSurface): boolean {
  if (surface === "admin") return isManagerRole(role);
  if (isKitchenRole(role)) return surface === "kds";
  return true;
}

/** Friendly reason shown when `canUseSurface` is false. */
export function surfaceDeniedMessage(role: string | null | undefined): string {
  return isKitchenRole(role) ? KITCHEN_ONLY_KDS_MESSAGE : ADMIN_MANAGER_ONLY_MESSAGE;
}

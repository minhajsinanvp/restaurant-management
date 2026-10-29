/** Where an error / not-found page sends people back to, per surface. */
export type SurfaceKey = "pos" | "kds" | "admin" | "superadmin" | "hub";

export type SurfaceHome = { surface: SurfaceKey; label: string; href: string; tone: "light" | "dark" };

const HOMES: Record<SurfaceKey, SurfaceHome> = {
  // The POS entry picks this device's home: Floor, or Billing / Open orders without Tables.
  pos: { surface: "pos", label: "Back to POS", href: "/pos", tone: "dark" },
  kds: { surface: "kds", label: "Back to kitchen board", href: "/kds/board", tone: "dark" },
  admin: { surface: "admin", label: "Back to dashboard", href: "/admin/dashboard", tone: "light" },
  superadmin: { surface: "superadmin", label: "Back to overview", href: "/superadmin", tone: "light" },
  hub: { surface: "hub", label: "Go to MeelMate home", href: "/", tone: "light" },
};

export function surfaceHome(key: SurfaceKey): SurfaceHome {
  return HOMES[key];
}

export function surfaceFromPath(pathname: string | null | undefined): SurfaceKey {
  const first = (pathname || "/").split("/")[1] || "";
  return first === "pos" || first === "kds" || first === "admin" || first === "superadmin" ? first : "hub";
}

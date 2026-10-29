"use client";

import { usePathname } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PosTopBar } from "@/components/pos/PosTopBar";
import { APP_MODULE, featuresForPosPath, moduleLabel } from "@/lib/planGates";
import { usePosFrame } from "@/lib/pos/posFrame";
import { loadPosHome, posHomePath, roleCanBill, type PosHomePath } from "@/lib/pos/quickBill";
import { clearSession } from "@/lib/pos/session";
import { usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";

const HOME_LABEL: Record<PosHomePath, string> = {
  "/pos/counter": "Back to Billing",
  "/pos/floor": "Back to floor",
  "/pos/open": "Back to Open orders",
};

/**
 * One switch check for every POS page (plan-modules.md § UI gating), mounted by the POS layout:
 * the POS app itself (`billing.pos`) on every page but the login, plus the page's own switch —
 * Floor (`tables.floor`), Bills and credit notes (`billing.bills`), Day (`billing.day_close`).
 *
 * - Checking (the stored session is being read, or a first visit on this device with nothing
 *   stored): a short "Opening POS…" and no page mounted, so no switched-off endpoint is called.
 * - POS billing off: the device leaves the POS (as the login gate does) and sees the
 *   unavailable screen.
 * - The page's switch off: the top bar plus "Not available for this shop" and a way back to
 *   this device's POS home.
 * - Signed out: the page runs and sends people to the login itself.
 */
export function PosModuleGate({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "";
  const session = usePosSession();
  const shop = usePosFeatures();
  const frame = usePosFrame();
  const required = featuresForPosPath(pathname);
  // Until the stored session is read nothing is mounted (no page mounts twice); signed out,
  // the page runs and sends people to the login itself.
  const gate =
    required.length === 0
      ? ({ state: "on" } as const)
      : !session.ready
        ? ({ state: "checking" } as const)
        : session.token
          ? shop.page(required)
          : ({ state: "on" } as const);
  const appOff = gate.state === "off" && gate.feature === APP_MODULE.pos;
  const serverSaid = shop.status === "ready";

  useEffect(() => {
    if (appOff && serverSaid) clearSession();
  }, [appOff, serverSaid]);

  if (gate.state === "checking") {
    return (
      <main className="main muted" role="status">
        Opening POS…
      </main>
    );
  }
  if (gate.state === "off") {
    if (gate.feature === APP_MODULE.pos) {
      return <PlanModuleUnavailable product="pos" feature={APP_MODULE.pos} />;
    }
    const canBill = roleCanBill(session.user?.role, frame?.waitersCanBill ?? true);
    const home = posHomePath({ canBill, hasTables: shop.has("tables.floor"), saved: loadPosHome() });
    return (
      <div className="app-shell">
        <OfflineBanner />
        <PosTopBar subtitle={moduleLabel(gate.feature)} />
        <main className="main">
          <PlanModuleUnavailable
            product="pos"
            feature={gate.feature}
            layout="panel"
            backHref={home}
            backLabel={HOME_LABEL[home]}
          />
        </main>
      </div>
    );
  }
  return <>{children}</>;
}

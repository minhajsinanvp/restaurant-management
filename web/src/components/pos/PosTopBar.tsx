"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { FullscreenButton } from "@/components/FullscreenButton";
import { PrinterStatusPill } from "@/components/pos/PrinterStatusPill";
import { StaffMenu } from "@/components/pos/StaffMenu";
import { APP_MODULE, POS_TAB_FEATURES, type PosTab } from "@/lib/planGates";
import { brand } from "@/lib/pos/brand";
import { useLiveFloor } from "@/lib/pos/liveFloor";
import { NO_OPEN_ORDERS, openOrdersCount, openOrdersHref } from "@/lib/pos/openTickets";
import { usePosFrame } from "@/lib/pos/posFrame";
import { roleCanBill, savePosHome } from "@/lib/pos/quickBill";
import { usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";
import { staffLabel } from "@/lib/staffLabel";

export type PosSection = "billing" | "floor" | "open" | "bills" | "day" | "account";

/** Which tab a POS path belongs to; a ticket counts as Billing for roles that bill. */
export function posSectionFor(pathname: string, canBill: boolean): PosSection | null {
  if (pathname.startsWith("/pos/counter")) return "billing";
  if (pathname.startsWith("/pos/ticket")) return canBill ? "billing" : "floor";
  // Billing staff reach the floor from the bill strip's All tables: it is part of Billing.
  if (pathname.startsWith("/pos/floor")) return canBill ? "billing" : "floor";
  if (pathname.startsWith("/pos/open")) return "open";
  if (pathname.startsWith("/pos/bills")) return "bills";
  if (pathname.startsWith("/pos/day")) return "day";
  if (pathname.startsWith("/pos/account")) return "account";
  return null;
}

/**
 * The one POS top bar (quick-bill.md § Top bar): the same tabs on every screen — Billing,
 * Floor, Open orders, Bills, Day — so no screen loses the way to the others, pinned to the top
 * of the window. Page-only controls (Unpaid bills, branch picker, New takeaway) go in
 * `children`; the printer pill, Full screen, Shortcuts and the name menu (clock, Admin,
 * Account, Sign out) sit at the end.
 */
export function PosTopBar({
  subtitle,
  children,
  onHelp,
  onNote,
  onError,
}: {
  /** Second line under the shop name ("Bills", "Table T4"); defaults to the shop's slug. */
  subtitle?: string;
  children?: ReactNode;
  /** Opens this page's shortcut list; no Shortcuts button without it. */
  onHelp?: () => void;
  /** Name-menu messages ("Clocked in"); the bar shows them itself when not given. */
  onNote?: (message: string) => void;
  onError?: (message: string) => void;
}) {
  const session = usePosSession();
  const frame = usePosFrame();
  const shop = usePosFeatures();
  const pathname = usePathname() || "";
  const [flash, setFlash] = useState<{ text: string; tone: "note" | "error" } | null>(null);
  const signedIn = session.ready && !!session.token;
  const live = useLiveFloor({ enabled: signedIn });

  useEffect(() => {
    if (!flash) return;
    const t = window.setTimeout(() => setFlash(null), 4000);
    return () => window.clearTimeout(t);
  }, [flash]);

  const role = session.user?.role ?? null;
  const canBill = roleCanBill(role, frame?.waitersCanBill ?? true);
  // Billing and Open orders are the POS app itself (the layout's gate checked it); the other
  // tabs follow their own switch (POS_TAB_FEATURES), hidden until the switches are known.
  const tabOn = (tab: PosTab) => POS_TAB_FEATURES[tab] === APP_MODULE.pos || shop.has(POS_TAB_FEATURES[tab]);
  const tables = tabOn("floor");
  const billsRole = ["owner", "manager", "cashier"].includes(role || "");
  const current = posSectionFor(pathname, canBill);
  const open = live ? openOrdersCount(live.orders, live.at) : NO_OPEN_ORDERS;

  const tabs: { key: PosSection; href: string; label: string; onClick?: () => void }[] = [];
  if (canBill) tabs.push({ key: "billing", href: "/pos/counter", label: "Billing", onClick: () => savePosHome("counter") });
  // Floor is a tab for waiters only; billing staff open it from the strip's All tables.
  if (tables && !canBill) tabs.push({ key: "floor", href: "/pos/floor", label: "Floor", onClick: () => savePosHome("floor") });
  tabs.push({ key: "open", href: openOrdersHref(current === "billing" ? "counter" : "floor"), label: "Open orders" });
  if (billsRole && tabOn("bills")) tabs.push({ key: "bills", href: "/pos/bills", label: "Bills" });
  if (billsRole && tabOn("day")) tabs.push({ key: "day", href: "/pos/day", label: "Day" });

  const shopName = frame?.shopName || session.slug || brand.name;

  return (
    <header className="topbar pos-topbar">
      <div className="brand-lockup">
        <Image src={brand.logoSrc} alt="" width={32} height={32} />
        <div>
          <strong>{session.ready ? shopName : brand.name}</strong>
          <span>{subtitle ?? (session.ready ? session.slug || "—" : "…")}</span>
        </div>
      </div>

      <nav className="pos-tabs" aria-label="POS sections">
        {tabs.map((tab) => {
          const active = tab.key === current;
          return (
            <Link
              key={tab.key}
              href={tab.href}
              className={`pos-tab${active ? " is-active" : ""}`}
              aria-current={active ? "page" : undefined}
              onClick={tab.onClick}
            >
              {tab.label}
              {tab.key === "open" && open.count > 0 ? (
                <>
                  <span className="pos-tab__count" aria-label={`${open.count} open`}>
                    {open.count}
                  </span>
                  {open.late ? <span className="pos-tab__late">{open.late} late</span> : null}
                </>
              ) : null}
            </Link>
          );
        })}
      </nav>

      <div className="topbar-actions pos-topbar__actions">
        {flash ? (
          <span className={`pos-topbar__flash${flash.tone === "error" ? " is-error" : ""}`} role="status">
            {flash.text}
          </span>
        ) : null}
        {children}
        <PrinterStatusPill />
        <FullscreenButton className="btn btn-ghost pos-icon-btn hide-phone" iconOnly />
        {onHelp ? (
          <button
            type="button"
            className="btn btn-ghost pos-icon-btn kbd-only"
            onClick={onHelp}
            aria-keyshortcuts="Shift+/ F1"
            aria-label="Keyboard shortcuts"
            title="Keyboard shortcuts (?)"
          >
            ?
          </button>
        ) : null}
        {session.ready && session.user ? (
          <StaffMenu
            name={staffLabel(session.user)}
            role={role}
            shifts={shop.has("staff.shifts")}
            expenses={canBill && shop.has("expenses.book")}
            onNote={onNote ?? ((text) => setFlash({ text, tone: "note" }))}
            onError={onError ?? ((text) => setFlash({ text, tone: "error" }))}
          />
        ) : null}
      </div>
    </header>
  );
}

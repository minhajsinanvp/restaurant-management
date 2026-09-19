"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

import { api } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { clearSession } from "@/lib/admin/session";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { LowStockBanner } from "@/components/admin/LowStockBanner";
import { PrintAgentBadge } from "@/components/admin/PrintAgentBadge";
import { staffLabel } from "@/lib/staffLabel";

export function AdminShell({ children }: { children: React.ReactNode }) {
  const session = useAdminSession();
  const pathname = usePathname();
  const router = useRouter();
  const [navOpen, setNavOpen] = useState(false);

  useEffect(() => {
    setNavOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!navOpen) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setNavOpen(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navOpen]);

  async function logout() {
    try {
      await api("/auth/logout/", { method: "POST" });
    } catch {
      /* ignore */
    }
    clearSession();
    router.replace("/admin/login");
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name} Admin</strong>
            <span>
              {session.ready
                ? `${session.slug || "—"} · ${staffLabel(session.user)}`
                : "…"}
            </span>
          </div>
          <PrintAgentBadge />
        </div>
        <button
          type="button"
          className="nav-toggle"
          aria-expanded={navOpen}
          aria-controls="admin-nav"
          onClick={() => setNavOpen((open) => !open)}
        >
          {navOpen ? "Close" : "Menu"}
        </button>
        <nav id="admin-nav" className={navOpen ? "nav is-open" : "nav"}>
          <Link
            href="/admin"
            className={pathname === "/admin" || pathname === "/admin/" ? "is-active" : ""}
          >
            Setup
          </Link>
          <Link href="/admin/tables" className={pathname.startsWith("/admin/tables") ? "is-active" : ""}>
            Tables
          </Link>
          <Link
            href="/admin/branches"
            className={pathname.startsWith("/admin/branches") ? "is-active" : ""}
          >
            Branches
          </Link>
          <Link
            href="/admin/reservations"
            className={pathname.startsWith("/admin/reservations") ? "is-active" : ""}
          >
            Reservations
          </Link>
          <Link href="/admin/menu" className={pathname.startsWith("/admin/menu") ? "is-active" : ""}>
            Menu
          </Link>
          <Link
            href="/admin/inventory"
            className={pathname.startsWith("/admin/inventory") ? "is-active" : ""}
          >
            Inventory
          </Link>
          <Link
            href="/admin/receive"
            className={pathname.startsWith("/admin/receive") ? "is-active" : ""}
          >
            Receive
          </Link>
          <Link
            href="/admin/suppliers"
            className={pathname.startsWith("/admin/suppliers") ? "is-active" : ""}
          >
            Suppliers
          </Link>
          <Link
            href="/admin/purchase-orders"
            className={pathname.startsWith("/admin/purchase-orders") ? "is-active" : ""}
          >
            POs
          </Link>
          <Link
            href="/admin/transfer"
            className={pathname.startsWith("/admin/transfer") ? "is-active" : ""}
          >
            Transfer
          </Link>
          <Link href="/admin/waste" className={pathname.startsWith("/admin/waste") ? "is-active" : ""}>
            Waste
          </Link>
          <Link href="/admin/reports" className={pathname.startsWith("/admin/reports") ? "is-active" : ""}>
            Reports
          </Link>
          <Link href="/admin/tax" className={pathname.startsWith("/admin/tax") ? "is-active" : ""}>
            Tax
          </Link>
          <Link href="/admin/staff" className={pathname.startsWith("/admin/staff") ? "is-active" : ""}>
            Staff
          </Link>
          <Link href="/admin/shifts" className={pathname.startsWith("/admin/shifts") ? "is-active" : ""}>
            Shifts
          </Link>
          <Link
            href="/admin/account"
            className={pathname.startsWith("/admin/account") ? "is-active" : ""}
          >
            Account
          </Link>
          <Link
            href="/admin/printer"
            className={pathname.startsWith("/admin/printer") ? "is-active" : ""}
          >
            Printer
          </Link>
          <button type="button" className="btn btn-ghost" onClick={() => void logout()}>
            Sign out
          </button>
        </nav>
      </header>
      <LowStockBanner />
      <main className="main">{children}</main>
    </div>
  );
}

"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import { api } from "@/lib/api";
import { brand } from "@/lib/brand";
import { clearSession } from "@/lib/session";
import { useAdminSession } from "@/lib/useAdminSession";
import { LowStockBanner } from "@/components/LowStockBanner";

export function AdminShell({ children }: { children: React.ReactNode }) {
  const session = useAdminSession();
  const pathname = usePathname();
  const router = useRouter();

  async function logout() {
    try {
      await api("/auth/logout/", { method: "POST" });
    } catch {
      /* ignore */
    }
    clearSession();
    router.replace("/login");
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
                ? `${session.slug || "—"} · ${session.user?.email || "—"}`
                : "…"}
            </span>
          </div>
        </div>
        <nav className="nav">
          <Link
            href="/"
            className={pathname === "/" ? "is-active" : ""}
          >
            Setup
          </Link>
          <Link href="/tables" className={pathname.startsWith("/tables") ? "is-active" : ""}>
            Tables
          </Link>
          <Link
            href="/branches"
            className={pathname.startsWith("/branches") ? "is-active" : ""}
          >
            Branches
          </Link>
          <Link
            href="/reservations"
            className={pathname.startsWith("/reservations") ? "is-active" : ""}
          >
            Reservations
          </Link>
          <Link href="/menu" className={pathname.startsWith("/menu") ? "is-active" : ""}>
            Menu
          </Link>
          <Link
            href="/inventory"
            className={pathname.startsWith("/inventory") ? "is-active" : ""}
          >
            Inventory
          </Link>
          <Link
            href="/receive"
            className={pathname.startsWith("/receive") ? "is-active" : ""}
          >
            Receive
          </Link>
          <Link
            href="/suppliers"
            className={pathname.startsWith("/suppliers") ? "is-active" : ""}
          >
            Suppliers
          </Link>
          <Link
            href="/purchase-orders"
            className={pathname.startsWith("/purchase-orders") ? "is-active" : ""}
          >
            POs
          </Link>
          <Link
            href="/transfer"
            className={pathname.startsWith("/transfer") ? "is-active" : ""}
          >
            Transfer
          </Link>
          <Link href="/waste" className={pathname.startsWith("/waste") ? "is-active" : ""}>
            Waste
          </Link>
          <Link href="/reports" className={pathname.startsWith("/reports") ? "is-active" : ""}>
            Reports
          </Link>
          <Link href="/tax" className={pathname.startsWith("/tax") ? "is-active" : ""}>
            Tax
          </Link>
          <Link href="/staff" className={pathname.startsWith("/staff") ? "is-active" : ""}>
            Staff
          </Link>
          <Link href="/shifts" className={pathname.startsWith("/shifts") ? "is-active" : ""}>
            Shifts
          </Link>
          <Link
            href="/account"
            className={pathname.startsWith("/account") ? "is-active" : ""}
          >
            Account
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

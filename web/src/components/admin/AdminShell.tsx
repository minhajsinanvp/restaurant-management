"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { AdminGlobalSearch } from "@/components/admin/AdminGlobalSearch";
import { AdminIdleLock } from "@/components/admin/AdminIdleLock";
import { BrandMark } from "@/components/BrandMark";
import { OrderComposer } from "@/components/admin/OrderComposer";
import { apiFetch, logout } from "@/lib/api";
import "@/styles/admin-shell-polish.css";

const NAV = [
  { href: "/admin", label: "Dashboard", icon: "home" },
  { href: "/admin/menu", label: "Menu", icon: "restaurant_menu" },
  { href: "/admin/categories", label: "Categories", icon: "category" },
  { href: "/admin/tables", label: "Tables", icon: "table_restaurant" },
  { href: "/admin/orders", label: "Serve", icon: "room_service" },
  { href: "/admin/staff", label: "Staff", icon: "badge" },
  { href: "/admin/reports", label: "Reports", icon: "assessment" },
  { href: "/admin/activity", label: "Activity", icon: "history" },
  { href: "/admin/settings", label: "Settings", icon: "settings" },
];

export function AdminShell({
  children,
  searchPlaceholder = "Search menu, tables, orders…",
}: {
  children: React.ReactNode;
  searchPlaceholder?: string;
}) {
  const pathname = usePathname();
  const [navOpen, setNavOpen] = useState(false);
  const [restaurantName, setRestaurantName] = useState("Restaurant");
  const [composeOpen, setComposeOpen] = useState(false);
  const [composeTableId, setComposeTableId] = useState<string | null>(null);
  const [searchToken, setSearchToken] = useState(0);

  useEffect(() => {
    apiFetch<{ tenant_name?: string | null; name?: string }>("/me")
      .then((user) => setRestaurantName(user.tenant_name || user.name || "Restaurant"))
      .catch(() => setRestaurantName("Restaurant"));
  }, []);

  useEffect(() => {
    setNavOpen(false);
  }, [pathname]);

  useEffect(() => {
    document.body.classList.toggle("admin-nav-open", navOpen);
    return () => document.body.classList.remove("admin-nav-open");
  }, [navOpen]);

  function takeOrder(tableId: string) {
    setComposeTableId(tableId);
    setComposeOpen(true);
  }

  function closeComposer() {
    setComposeOpen(false);
    setComposeTableId(null);
  }

  function onOrderCreated() {
    setSearchToken((n) => n + 1);
    closeComposer();
  }

  return (
    <AdminIdleLock>
    <div className={`app admin-app admin-theme-warm${navOpen ? " nav-open" : ""}`}>
      <button
        type="button"
        className="sidebar-backdrop"
        aria-label="Close menu"
        onClick={() => setNavOpen(false)}
      />
      <aside className={`sidebar${navOpen ? " is-open" : ""}`} id="admin-sidebar">
        <div className="sidebar-brand">
          <BrandMark size={32} subtitle="Manager portal" />
        </div>
        <nav className="sidebar-nav">
          {NAV.map((item) => {
            const active =
              item.href === "/admin" ? pathname === "/admin" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`nav-link${active ? " is-active" : ""}`}
                onClick={() => setNavOpen(false)}
              >
                <span className="material-symbols-outlined">{item.icon}</span>
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="sidebar-foot">
          <button
            type="button"
            className="nav-link admin-logout"
            onClick={() => logout()}
          >
            <span className="material-symbols-outlined">power_settings_new</span>
            Logout
          </button>
        </div>
      </aside>
      <div className="shell-main">
        <header className="topbar">
          <button
            type="button"
            className="menu-toggle"
            aria-expanded={navOpen}
            aria-controls="admin-sidebar"
            aria-label="Open menu"
            onClick={() => setNavOpen(true)}
          >
            <span className="material-symbols-outlined">menu</span>
          </button>
          <AdminGlobalSearch
            placeholder={searchPlaceholder}
            onTakeOrder={takeOrder}
            refreshToken={searchToken}
          />
          <div className="topbar-right">
            <div className="user-chip">
              <span className="avatar">
                <span className="material-symbols-outlined">person</span>
              </span>
              <span className="user-chip-text">
                <strong>{restaurantName}</strong>
              </span>
            </div>
          </div>
        </header>
        <main className="content">
          {composeOpen ? (
            <OrderComposer
              open={composeOpen}
              initialTableId={composeTableId}
              onClose={closeComposer}
              onCreated={onOrderCreated}
            />
          ) : (
            children
          )}
        </main>
      </div>
    </div>
    </AdminIdleLock>
  );
}

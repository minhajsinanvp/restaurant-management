"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { brand } from "@/brand";
import { apiFetch, logout } from "@/lib/api";
import "@/styles/admin-shell-polish.css";

const NAV = [
  { href: "/admin", label: "Dashboard", icon: "home" },
  { href: "/admin/menu", label: "Menu", icon: "restaurant_menu" },
  { href: "/admin/categories", label: "Categories", icon: "category" },
  { href: "/admin/tables", label: "Tables", icon: "table_restaurant" },
  { href: "/admin/orders", label: "Orders", icon: "receipt_long" },
  { href: "/admin/billing", label: "Billing", icon: "payments" },
  { href: "/admin/staff", label: "Staff", icon: "badge" },
  { href: "/admin/printers", label: "Printers", icon: "print" },
  { href: "/admin/reports", label: "Reports", icon: "assessment" },
  { href: "/admin/settings", label: "Settings", icon: "settings" },
];

export function AdminShell({
  children,
  searchPlaceholder = "Search…",
}: {
  children: React.ReactNode;
  searchPlaceholder?: string;
}) {
  const pathname = usePathname();
  const [navOpen, setNavOpen] = useState(false);
  const [restaurantName, setRestaurantName] = useState("Restaurant");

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

  return (
    <div className={`app admin-app admin-theme-warm${navOpen ? " nav-open" : ""}`}>
      <button
        type="button"
        className="sidebar-backdrop"
        aria-label="Close menu"
        onClick={() => setNavOpen(false)}
      />
      <aside className={`sidebar${navOpen ? " is-open" : ""}`} id="admin-sidebar">
        <div className="sidebar-brand">
          <strong>{brand.name}</strong>
          <span>Manager portal</span>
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
            onClick={logout}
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
          <label className="topbar-search">
            <span className="material-symbols-outlined">search</span>
            <input type="search" placeholder={searchPlaceholder} aria-label="Search" />
          </label>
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
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

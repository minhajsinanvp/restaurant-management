import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";

import { brand } from "@/lib/admin/brand";
import { AdminIcon, type AdminIconName } from "./AdminIcon";

export type LoginProduct = "admin" | "ops" | "pos" | "kds" | "hub";

type ProductCopy = {
  brandSub: string;
  topNote: string;
  formAria: string;
  security: string;
  eyebrow: string;
  headline: ReactNode;
  blurb: ReactNode;
  illustrationTitle: string;
  floorLabel: string;
  noteTitle: string;
  noteSub: string;
  features: { icon: AdminIconName; label: string }[];
  footer: string;
};

const COPY: Record<LoginProduct, ProductCopy> = {
  hub: {
    brandSub: "RESTAURANT MANAGEMENT",
    topNote: "WELCOME TO MEELMATE",
    formAria: "Request a shop or sign in",
    security: "We only use this to set up your restaurant.",
    eyebrow: "FOR CAFES & RESTAURANTS",
    headline: (
      <>
        Run your shop <br />with <em>MeelMate.</em>
      </>
    ),
    blurb: (
      <>
        Billing, kitchen, and admin in one place.
        <br className="desktop-break" /> Request a shop below — or sign in if you
        already have one.
      </>
    ),
    illustrationTitle: "Your restaurant, connected",
    floorLabel: "Dining room",
    noteTitle: "Ready for service",
    noteSub: "From the kitchen to the front of house",
    features: [
      { icon: "menu", label: "Menu & tables" },
      { icon: "inventory", label: "Stock & supplies" },
      { icon: "team", label: "Your team" },
    ],
    footer: "Less busywork. More hospitality.",
  },
  admin: {
    brandSub: "RESTAURANT MANAGEMENT",
    topNote: "YOUR RESTAURANT WORKSPACE",
    formAria: "Restaurant admin sign in",
    security: "Your restaurant. Your workspace.",
    eyebrow: "MADE FOR HOSPITALITY",
    headline: (
      <>
        Good service starts <br />behind the <em>scenes.</em>
      </>
    ),
    blurb: (
      <>
        Your menu, your team, your entire restaurant.
        <br className="desktop-break" /> A little more connected. A lot more in
        control.
      </>
    ),
    illustrationTitle: "Your restaurant, connected",
    floorLabel: "Dining room",
    noteTitle: "Ready for service",
    noteSub: "From the kitchen to the front of house",
    features: [
      { icon: "menu", label: "Menu & tables" },
      { icon: "inventory", label: "Stock & supplies" },
      { icon: "team", label: "Your team" },
    ],
    footer: "Less busywork. More hospitality.",
  },
  ops: {
    brandSub: "RESTAURANT MANAGEMENT",
    topNote: "MEELMATE OPERATIONS",
    formAria: "Superadmin sign in",
    security: "Staff access to MeelMate operations",
    eyebrow: "MADE FOR HOSPITALITY",
    headline: (
      <>
        Good service starts <br />behind the <em>scenes.</em>
      </>
    ),
    blurb: (
      <>
        Your menu, your team, your entire restaurant.
        <br className="desktop-break" /> A little more connected. A lot more in
        control.
      </>
    ),
    illustrationTitle: "Your restaurant, connected",
    floorLabel: "Dining room",
    noteTitle: "Ready for service",
    noteSub: "From the kitchen to the front of house",
    features: [
      { icon: "menu", label: "Menu & tables" },
      { icon: "inventory", label: "Stock & supplies" },
      { icon: "team", label: "Your team" },
    ],
    footer: "Less busywork. More hospitality.",
  },
  pos: {
    brandSub: "POINT OF SALE",
    topNote: "FLOOR & TICKETS",
    formAria: "POS sign in",
    security: "Staff POS access for your restaurant",
    eyebrow: "FRONT OF HOUSE",
    headline: (
      <>
        Fast tickets from <br />the <em>floor.</em>
      </>
    ),
    blurb: (
      <>
        Tables, takeaway, and bills in one place.
        <br className="desktop-break" /> Built for cashiers and wait staff.
      </>
    ),
    illustrationTitle: "Your floor, live",
    floorLabel: "Dining room",
    noteTitle: "Ready to take orders",
    noteSub: "Seat guests · fire kitchen · close bills",
    features: [
      { icon: "restaurant", label: "Tables & seats" },
      { icon: "menu", label: "Menu & tickets" },
      { icon: "reports", label: "Pay & close" },
    ],
    footer: "Less waiting. More serving.",
  },
  kds: {
    brandSub: "KITCHEN DISPLAY",
    topNote: "KITCHEN BOARD",
    formAria: "KDS sign in",
    security: "Kitchen staff access for your restaurant",
    eyebrow: "BACK OF HOUSE",
    headline: (
      <>
        Keep the line <br />moving <em>smoothly.</em>
      </>
    ),
    blurb: (
      <>
        See tickets as they fire. Bump when ready.
        <br className="desktop-break" /> Built for the pass.
      </>
    ),
    illustrationTitle: "Kitchen tickets, live",
    floorLabel: "Expo board",
    noteTitle: "Ready for the pass",
    noteSub: "Preparing → ready → served",
    features: [
      { icon: "menu", label: "Live tickets" },
      { icon: "check", label: "Bump ready" },
      { icon: "team", label: "Kitchen crew" },
    ],
    footer: "Less noise. More flow.",
  },
};

export function AdminLoginLayout({
  children,
  operations = false,
  product,
  storyMode = "full",
}: {
  children: ReactNode;
  operations?: boolean;
  product?: LoginProduct;
  /** full = illustration + feature chips; simple = brand + headline only (no cards) */
  storyMode?: "full" | "simple";
}) {
  const kind: LoginProduct = product ?? (operations ? "ops" : "admin");
  const copy = COPY[kind];
  const showCards = storyMode === "full";

  return (
    <main className="admin-login">
      <section className="login-story" aria-label="MeelMate restaurant management">
        <Link href="/" className="login-brand">
          <Image src={brand.logoSrc} alt="" width={44} height={44} priority />
          <span>
            {brand.name}
            <small>{copy.brandSub}</small>
          </span>
        </Link>
        <div className="login-story-content">
          <span className="login-eyebrow">
            <span /> {copy.eyebrow}
          </span>
          <h1>{copy.headline}</h1>
          <p>{copy.blurb}</p>
          {showCards ? (
            <>
              <div className="restaurant-illustration" aria-hidden="true">
                <div className="illustration-heading">
                  <span>
                    <AdminIcon name="restaurant" /> {copy.illustrationTitle}
                  </span>
                  <span className="illustration-dots">•••</span>
                </div>
                <div className="illustration-body">
                  <div className="illustration-sidebar">
                    <AdminIcon name="overview" />
                    <AdminIcon name="restaurant" />
                    <AdminIcon name="menu" />
                    <AdminIcon name="reports" />
                  </div>
                  <div className="floor-preview">
                    <div className="floor-preview-heading">
                      <span>{copy.floorLabel}</span>
                      <small>FLOOR PLAN</small>
                    </div>
                    <div className="floor-tables">
                      {[1, 2, 3, 4, 5, 6].map((table) => (
                        <div key={table} className={`floor-table table-${table}`}>
                          <span>0{table}</span>
                        </div>
                      ))}
                    </div>
                    <div className="floor-legend">
                      <span /> Everything in its place
                    </div>
                  </div>
                </div>
                <div className="illustration-note">
                  <span>
                    <AdminIcon name="check" />
                  </span>
                  <div>
                    {copy.noteTitle}
                    <small>{copy.noteSub}</small>
                  </div>
                </div>
              </div>
              <div className="login-features">
                {copy.features.map((f) => (
                  <span key={f.label}>
                    <AdminIcon name={f.icon} /> {f.label}
                  </span>
                ))}
              </div>
            </>
          ) : null}
        </div>
        <p className="login-story-footer">{copy.footer}</p>
      </section>
      <section className="login-form-side" aria-label={copy.formAria}>
        <div className="login-top-note">{copy.topNote}</div>
        <div className="login-form-content">{children}</div>
        <p className="login-security">
          <AdminIcon name="lock" width={14} height={14} /> {copy.security}
        </p>
      </section>
    </main>
  );
}

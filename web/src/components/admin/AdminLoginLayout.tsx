import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";

import { brand } from "@/lib/admin/brand";
import { AdminIcon } from "./AdminIcon";

export function AdminLoginLayout({ children, operations = false }: { children: ReactNode; operations?: boolean }) {
  return (
    <main className="admin-login">
      <section className="login-story" aria-label="MeelMate restaurant management">
        <Link href="/" className="login-brand">
          <Image src={brand.logoSrc} alt="" width={44} height={44} priority />
          <span>{brand.name}<small>RESTAURANT MANAGEMENT</small></span>
        </Link>
        <div className="login-story-content">
          <span className="login-eyebrow"><span /> MADE FOR HOSPITALITY</span>
          <h1>Good service starts <br />behind the <em>scenes.</em></h1>
          <p>Your menu, your team, your entire restaurant.<br className="desktop-break" /> A little more connected. A lot more in control.</p>
          <div className="restaurant-illustration" aria-hidden="true">
            <div className="illustration-heading"><span><AdminIcon name="restaurant" /> Your restaurant, connected</span><span className="illustration-dots">•••</span></div>
            <div className="illustration-body">
              <div className="illustration-sidebar"><AdminIcon name="overview" /><AdminIcon name="restaurant" /><AdminIcon name="menu" /><AdminIcon name="reports" /></div>
              <div className="floor-preview">
                <div className="floor-preview-heading"><span>Dining room</span><small>FLOOR PLAN</small></div>
                <div className="floor-tables">{[1, 2, 3, 4, 5, 6].map((table) => <div key={table} className={`floor-table table-${table}`}><span>0{table}</span></div>)}</div>
                <div className="floor-legend"><span /> Everything in its place</div>
              </div>
            </div>
            <div className="illustration-note"><span><AdminIcon name="check" /></span><div>Ready for service<small>From the kitchen to the front of house</small></div></div>
          </div>
          <div className="login-features"><span><AdminIcon name="menu" /> Menu & tables</span><span><AdminIcon name="inventory" /> Stock & supplies</span><span><AdminIcon name="team" /> Your team</span></div>
        </div>
        <p className="login-story-footer">Less busywork. More hospitality.</p>
      </section>
      <section className="login-form-side" aria-label={operations ? "Superadmin sign in" : "Restaurant admin sign in"}>
        <div className="login-top-note">{operations ? "MEELMATE OPERATIONS" : "YOUR RESTAURANT WORKSPACE"}</div>
        <div className="login-form-content">{children}</div>
        <p className="login-security"><AdminIcon name="lock" width={14} height={14} /> {operations ? "Staff access to MeelMate operations" : "Your restaurant. Your workspace."}</p>
      </section>
    </main>
  );
}

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ShopEnquiryForm } from "@/components/ShopEnquiryForm";
import { tenantSlugFromHost } from "@/lib/tenantHost";

const modules = [
  { number: "01", icon: "↗", title: "POS & billing", description: "Take orders, manage open tickets, and bring every service to a clear bill." },
  { number: "02", icon: "≋", title: "Kitchen display", description: "Give the kitchen a dedicated order board to move tickets from preparation to ready." },
  { number: "03", icon: "▤", title: "Inventory & purchasing", description: "Manage stock, suppliers, purchase orders, receiving, transfers, and waste." },
  { number: "04", icon: "⊞", title: "Menu & tables", description: "Keep your menu organised and your floor connected, with tables and reservations in one place." },
  { number: "05", icon: "◷", title: "Staff & shifts", description: "Manage your team and shift records, with staff clock-in and clock-out." },
  { number: "06", icon: "▥", title: "Reports & branches", description: "Review business reports and manage branch operations from your restaurant workspace." },
];

/** Apex hub. Cafe hosts: middleware (+ client fallback) → `/admin/login`. */
export function HubLanding() {
  const router = useRouter();
  const [redirecting, setRedirecting] = useState(false);

  useEffect(() => {
    if (!tenantSlugFromHost()) return;
    setRedirecting(true);
    router.replace("/admin/login");
  }, [router]);

  if (redirecting) {
    return (
      <main className="mm-landing">
        <div className="mm-container" role="status">Opening shop login…</div>
      </main>
    );
  }

  return (
    <div className="mm-landing">
      <header className="mm-header mm-container">
        <a className="mm-brand" href="#" aria-label="MeelMate home">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/brand/meelmate-logo.png" alt="MeelMate" width={160} height={48} />
        </a>
        <nav className="mm-nav" aria-label="Main navigation">
          <a href="#modules">What’s inside</a>
          <a href="#workflow">How it works</a>
          <Link href="/admin/login">Shop login</Link>
          <a className="mm-button mm-button-primary" href="#enquiry">Let’s talk <span aria-hidden="true">↗</span></a>
        </nav>
        <details className="mm-mobile-nav">
          <summary>Menu</summary>
          <nav aria-label="Mobile navigation">
            <a href="#modules">What’s inside</a>
            <a href="#workflow">How it works</a>
            <Link href="/admin/login">Shop login</Link>
            <a href="#enquiry">Let’s talk</a>
          </nav>
        </details>
      </header>

      <main>
        <section className="mm-hero mm-container" aria-labelledby="hero-title">
          <div className="mm-hero-copy">
            <p className="mm-eyebrow">A little order. A lot more hospitality.</p>
            <h1 id="hero-title">Good food.<br />Great service.<br /><em>One calm workspace.</em></h1>
            <p>Your restaurant has enough moving parts. Bring orders, kitchen, stock, and your team together with MeelMate.</p>
            <div className="mm-hero-actions">
              <a className="mm-button mm-button-primary" href="#enquiry">Find your restaurant’s fit <span aria-hidden="true">↗</span></a>
              <a className="mm-button mm-button-secondary" href="#modules">Explore the workspace <span aria-hidden="true">↓</span></a>
            </div>
            <p className="mm-hero-note">For cafés, restaurants, and the people who keep them running.</p>
          </div>

          <figure className="mm-preview" aria-label="Illustrative restaurant dashboard">
            <div className="mm-preview-top">
              <span><strong>MeelMate</strong> / The neighbourhood café</span>
              <span className="mm-status">Sample workspace</span>
            </div>
            <div className="mm-preview-body">
              <div className="mm-preview-sidebar" aria-hidden="true">
                <strong>m.</strong>
                <span>Overview</span><span>Orders</span><span>Kitchen</span><span>Inventory</span><span>Team</span>
              </div>
              <div className="mm-preview-main">
                <p className="mm-eyebrow">THE DAILY PICTURE</p>
                <h2>Ready for service.</h2>
                <p>Front of house, meet back of house.</p>
                <div className="mm-preview-stats">
                  <div className="mm-preview-stat"><span>Floor</span><strong>Tables ready</strong><small>Make room for good company</small></div>
                  <div className="mm-preview-stat"><span>Kitchen</span><strong>Orders in view</strong><small>Keep the next ticket moving</small></div>
                  <div className="mm-preview-stat"><span>Stock</span><strong>Prep in place</strong><small>Know what’s on the shelf</small></div>
                </div>
                <div className="mm-preview-orders">
                  <h3>A taste of the order board</h3>
                  <div className="mm-preview-order"><span><strong>Table 04</strong><small>Garden sandwich · Iced coffee</small></span><span className="mm-status">Preparing</span></div>
                  <div className="mm-preview-order"><span><strong>Table 02</strong><small>House pasta · Lemon soda</small></span><span className="mm-status">Ready</span></div>
                  <div className="mm-preview-order"><span><strong>Takeaway</strong><small>Flat white · Butter croissant</small></span><span className="mm-status">New order</span></div>
                </div>
              </div>
            </div>
            <figcaption className="mm-preview-caption">Illustrative preview · Sample orders, not live restaurant data.</figcaption>
          </figure>
        </section>

        <div className="mm-proof-strip">
          <div className="mm-container"><span>From the first order to the last bill.</span><span>Front of house</span><span>Back of house</span><span>In one workspace</span></div>
        </div>

        <section className="mm-section mm-container" id="modules" aria-labelledby="modules-title">
          <div className="mm-section-heading">
            <p className="mm-eyebrow">EVERY PART OF YOUR RESTAURANT</p>
            <h2 id="modules-title">Less juggling.<br /><em>More working together.</em></h2>
            <p>Connected tools for the everyday work of running a restaurant, from the floor to the stockroom.</p>
          </div>
          <div className="mm-module-grid">
            {modules.map((module) => (
              <article className="mm-module-card" key={module.number}>
                <span className="mm-module-icon" aria-hidden="true">{module.icon}</span>
                <span className="mm-module-number" aria-hidden="true">{module.number}</span>
                <h3>{module.title}</h3>
                <p>{module.description}</p>
              </article>
            ))}
          </div>
        </section>

        <section className="mm-section mm-container" id="workflow" aria-labelledby="workflow-title">
          <div className="mm-section-heading">
            <p className="mm-eyebrow">A NATURAL RHYTHM</p>
            <h2 id="workflow-title">From “hello” to<br /><em>“see you again.”</em></h2>
            <p>A connected flow that follows your service.</p>
          </div>
          <div className="mm-workflow">
            <article className="mm-step"><span className="mm-module-number">01 / TAKE THE ORDER</span><h3>Start at the table.</h3><p>Open a ticket, add items from your menu, and keep the order tied to the table or takeaway.</p></article>
            <article className="mm-step"><span className="mm-module-number">02 / KEEP IT MOVING</span><h3>Give the kitchen clarity.</h3><p>Follow tickets on the kitchen display as your team prepares orders and marks them ready.</p></article>
            <article className="mm-step"><span className="mm-module-number">03 / CLOSE THE LOOP</span><h3>Finish with the full picture.</h3><p>Complete billing, then review reports, stock, and shift records to plan the next service.</p></article>
          </div>
        </section>

        <section className="mm-mobile-section mm-container" aria-labelledby="mobile-title">
          <div className="mm-mobile-copy">
            <p className="mm-eyebrow">THE RESTAURANT IN YOUR POCKET</p>
            <h2 id="mobile-title">Keep the day moving,<br /><em>wherever you are.</em></h2>
            <p>MeelMate works around the pace of your service. Check in on orders, shifts, stock, and branches from the devices your team already uses.</p>
            <ul className="mm-check-list">
              <li>See what needs attention at a glance</li>
              <li>Give every team member a clear next step</li>
              <li>Stay close to every branch as you grow</li>
            </ul>
          </div>
          <div className="mm-phone" aria-label="Illustrative mobile workspace preview">
            <div className="mm-phone-top"><span>9:41</span><strong>MeelMate</strong><span>•••</span></div>
            <div className="mm-phone-content"><p className="mm-eyebrow">TODAY</p><h3>Good morning,<br />let’s make it flow.</h3><div className="mm-phone-row"><span>Kitchen board</span><strong>In motion</strong></div><div className="mm-phone-row"><span>Team shifts</span><strong>In place</strong></div><div className="mm-phone-row"><span>Stock watch</span><strong>Up to date</strong></div></div>
          </div>
        </section>

        <section className="mm-enquiry mm-container" id="enquiry" aria-labelledby="enquiry-title">
          <div className="mm-enquiry-copy">
            <p className="mm-eyebrow">MAKE ROOM FOR WHAT MATTERS</p>
            <h2 id="enquiry-title">Your next service<br /><em>starts here.</em></h2>
            <p>Tell us a little about your restaurant. We’ll help you find the right way to bring your workspace together.</p>
            <p className="mm-hero-note">Already have a shop? <Link href="/admin/login">Log in with your shop code ↗</Link></p>
          </div>
          <div className="mm-enquiry-card">
            <ShopEnquiryForm sourcePath="/" variant="hub" allowSlugEdit />
          </div>
        </section>
      </main>
      <footer className="mm-footer">
        <div className="mm-container">
          <div className="mm-brand">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/brand/meelmate-logo.png" alt="MeelMate" width={140} height={42} />
          </div>
          <p>Tools for the people behind good food.</p>
          <nav className="mm-footer-links" aria-label="Footer navigation">
            <a href="#modules">Workspace</a><a href="#workflow">How it works</a><a href="#enquiry">Get started</a><Link href="/admin/login">Shop login</Link>
          </nav>
          <small>© {new Date().getFullYear()} MeelMate. Made for better service.</small>
        </div>
      </footer>
    </div>
  );
}

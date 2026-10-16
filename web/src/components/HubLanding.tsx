"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ShopEnquiryForm } from "@/components/ShopEnquiryForm";
import { tenantSlugFromHost } from "@/lib/tenantHost";

const modules = [
  { number: "01", title: "POS & billing", description: "Take orders, keep open tickets, and close them to a bill." },
  { number: "02", title: "Kitchen display", description: "The kitchen gets its own board, from new ticket to ready." },
  { number: "03", title: "Inventory & purchasing", description: "Stock, suppliers, purchase orders, receiving, transfers, and waste." },
  { number: "04", title: "Menu & tables", description: "Menu, floor tables, and reservations in the same shop." },
  { number: "05", title: "Staff & shifts", description: "Team records, with clock-in and clock-out on a shift." },
  { number: "06", title: "Reports & branches", description: "Day reports, and more than one branch when you grow." },
];

const steps = [
  {
    number: "1",
    title: "Take the order",
    description: "Tap the items on a phone or tablet. The order stays with the table or the takeaway.",
    image: "/brand/landing/pos.jpg",
    alt: "POS order screen with the menu and the table ticket",
  },
  {
    number: "2",
    title: "Kitchen sees it",
    description: "The same order shows on the kitchen tablet until the plate is ready.",
    image: "/brand/landing/kds.jpg",
    alt: "Kitchen tickets with items to mark ready or served",
  },
  {
    number: "3",
    title: "Bill and close",
    description: "Finish the bill, then check reports, stock, and the shift.",
    image: "/brand/landing/bill.jpg",
    alt: "Bill with cash, UPI, and card payment",
  },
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
        <div className="mm-container mm-redirect" role="status">Opening shop login…</div>
      </main>
    );
  }

  return (
    <div className="mm-landing">
      <header className="mm-header">
        <div className="mm-container">
        <a className="mm-brand" href="#top" aria-label="MeelMate home">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/brand/meelmate-logo.png" alt="" width={44} height={44} />
          <span>MeelMate</span>
        </a>
        <nav className="mm-nav" aria-label="Main navigation">
          <a href="#modules">What’s inside</a>
          <a href="#workflow">How it works</a>
          <Link className="mm-attn" href="/admin/login">Shop login</Link>
          <a className="mm-button mm-button-primary mm-attn" href="#enquiry">Request a shop</a>
        </nav>
        <details className="mm-mobile-nav">
          <summary>Menu</summary>
          <nav aria-label="Mobile navigation">
            <a href="#modules">What’s inside</a>
            <a href="#workflow">How it works</a>
            <Link className="mm-attn" href="/admin/login">Shop login</Link>
            <a className="mm-attn" href="#enquiry">Request a shop</a>
          </nav>
        </details>
        </div>
      </header>

      <main>
        <section className="mm-hero mm-container" aria-labelledby="hero-title">
          <div className="mm-hero-copy">
            <h1 id="hero-title">
              <span className="mm-hero-line">Billing, kitchen,</span>
              <span className="mm-hero-line">and stock</span>
              <span className="mm-hero-line mm-hero-hit">in one shop.</span>
            </h1>
            <p>
              MeelMate is the workspace for a café or restaurant. Orders, the kitchen
              board, the menu, tables, staff shifts, and reports stay together.
            </p>
            <div className="mm-hero-actions">
              <a className="mm-button mm-button-primary mm-attn" href="#enquiry">Request a shop</a>
              <a className="mm-button mm-button-secondary" href="#modules">What’s inside</a>
            </div>
          </div>

          <figure className="mm-hero-art">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src="/brand/landing/admin.jpg?v=4"
              alt="Shop admin dashboard with the sidebar menu, sales cards, and recent bills"
              width={1600}
              height={1018}
            />
          </figure>
        </section>

        <div className="mm-board" aria-hidden="true">
          <div className="mm-container">
            <span>Billing</span>
            <span>Kitchen</span>
            <span>Menu</span>
            <span>Tables</span>
            <span>Stock</span>
            <span>Staff</span>
          </div>
        </div>

        <section className="mm-section mm-container" id="modules" aria-labelledby="modules-title">
          <div className="mm-section-heading">
            <h2 id="modules-title">What’s in the shop</h2>
            <p>The everyday jobs, from the floor to the stockroom.</p>
          </div>
          <div className="mm-module-grid">
            {modules.map((module) => (
              <article className="mm-module-card" key={module.number}>
                <h3>
                  <span>{module.number}</span>
                  {module.title}
                </h3>
                <p>{module.description}</p>
              </article>
            ))}
          </div>
        </section>

        <section className="mm-section mm-container" id="workflow" aria-labelledby="workflow-title">
          <div className="mm-section-heading">
            <h2 id="workflow-title">How a service runs</h2>
            <p>One ticket, from the table to the bill.</p>
          </div>
          <ol className="mm-steps">
            {steps.map((step) => (
              <li key={step.number}>
                <div className="mm-step-title">
                  <span>{step.number}</span>
                  <h3>{step.title}</h3>
                </div>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`${step.image}?v=3`} alt={step.alt} width={1600} height={1000} />
                <p>{step.description}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="mm-note" aria-labelledby="counter-title">
          <div className="mm-container">
            <div className="mm-note-copy">
              <h2 id="counter-title">On the counter, or on a phone.</h2>
              <p>
                The same shop works on the computer at the counter and on the phone
                your team already carries. Orders, shifts, and stock stay in one place.
              </p>
            </div>
          </div>
        </section>

        <section className="mm-enquiry" id="enquiry" aria-labelledby="enquiry-title">
          <div className="mm-container">
            <div className="mm-enquiry-copy">
              <h2 id="enquiry-title">Tell us about the restaurant.</h2>
              <p>Leave a name, a phone number, and the shop code you want. We will write back.</p>
              <p className="mm-login-note">
                Already have a shop? <Link href="/admin/login">Log in</Link>
              </p>
            </div>
            <div className="mm-enquiry-card">
              <ShopEnquiryForm sourcePath="/" variant="hub" allowSlugEdit />
            </div>
          </div>
        </section>
      </main>

      <footer className="mm-footer">
        <div className="mm-container">
          <strong>MeelMate</strong>
          <p>Workspace for the restaurant.</p>
          <nav className="mm-footer-links" aria-label="Footer navigation">
            <a href="#modules">What’s inside</a>
            <a href="#workflow">How it works</a>
            <a href="#enquiry">Request a shop</a>
            <Link href="/admin/login">Shop login</Link>
          </nav>
          <small>© {new Date().getFullYear()} MeelMate</small>
        </div>
      </footer>
    </div>
  );
}

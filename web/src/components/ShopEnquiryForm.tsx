"use client";

import { FormEvent, useState } from "react";

import { submitEnquiry } from "@/lib/shopEnquiry";

type Props = {
  requestedSlug: string;
  sourcePath: string;
  /** admin uses branded form classes; pos/kds use simpler panel fields */
  variant?: "admin" | "panel";
};

export function ShopEnquiryForm({ requestedSlug, sourcePath, variant = "panel" }: Props) {
  const [businessName, setBusinessName] = useState("");
  const [contactName, setContactName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await submitEnquiry({
        requested_slug: requestedSlug,
        business_name: businessName.trim(),
        contact_name: contactName.trim(),
        email: email.trim(),
        phone: phone.trim() || undefined,
        message: message.trim() || undefined,
        source_path: sourcePath,
      });
      setDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not submit enquiry");
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <div className={variant === "admin" ? "admin-login-form" : undefined}>
        {variant === "admin" ? (
          <>
            <span className="login-form-kicker">ENQUIRY SENT</span>
            <h2>Thanks — we got it.</h2>
            <p className="login-intro">
              Our team will reach out about <strong>{requestedSlug}</strong>.meelmate.in
              shortly.
            </p>
          </>
        ) : (
          <>
            <h1>Enquiry sent</h1>
            <p className="muted">
              We will contact you about <code>{requestedSlug}</code> soon.
            </p>
          </>
        )}
      </div>
    );
  }

  const formClass = variant === "admin" ? "admin-login-form" : undefined;

  return (
    <form className={formClass} onSubmit={onSubmit} aria-busy={busy}>
      {variant === "admin" ? (
        <>
          <span className="login-form-kicker">NEW SHOP</span>
          <h2>This shop is not live yet.</h2>
          <p className="login-intro">
            No restaurant is registered at <strong>{requestedSlug}</strong>.meelmate.in.
            Leave your details and we will set you up.
          </p>
          <div className="login-shop">{requestedSlug}</div>
        </>
      ) : (
        <>
          <h1>Shop not found</h1>
          <p className="muted" style={{ marginTop: 0 }}>
            No shop for <code>{requestedSlug}</code>. Send an enquiry to get started.
          </p>
        </>
      )}
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      <div className="field">
        <label htmlFor="enq-business">Restaurant / business name</label>
        <input
          id="enq-business"
          value={businessName}
          onChange={(e) => setBusinessName(e.target.value)}
          required
          autoComplete="organization"
        />
      </div>
      <div className="field">
        <label htmlFor="enq-contact">Your name</label>
        <input
          id="enq-contact"
          value={contactName}
          onChange={(e) => setContactName(e.target.value)}
          required
          autoComplete="name"
        />
      </div>
      <div className="field">
        <label htmlFor="enq-email">Email</label>
        <input
          id="enq-email"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          required
          autoComplete="email"
        />
      </div>
      <div className="field">
        <label htmlFor="enq-phone">Phone (optional)</label>
        <input
          id="enq-phone"
          type="tel"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          autoComplete="tel"
        />
      </div>
      <div className="field">
        <label htmlFor="enq-message">Message (optional)</label>
        <textarea
          id="enq-message"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          rows={3}
          style={{ width: "100%", resize: "vertical" }}
        />
      </div>
      <button
        className={variant === "admin" ? "btn login-submit" : "btn btn-primary"}
        type="submit"
        disabled={busy}
        style={variant === "panel" ? { width: "100%" } : undefined}
      >
        {busy ? "Sending…" : "Submit enquiry"}
      </button>
    </form>
  );
}

"use client";

import { FormEvent, useState } from "react";

import { submitEnquiry } from "@/lib/shopEnquiry";

type Props = {
  /** Prefill / fixed slug (cafe host). Hub may leave empty when allowSlugEdit. */
  requestedSlug?: string;
  sourcePath: string;
  /** admin/hub use branded form classes; pos/kds use simpler panel fields */
  variant?: "admin" | "panel" | "hub";
  /** Hub landing: visitor picks desired shop code */
  allowSlugEdit?: boolean;
};

export function ShopEnquiryForm({
  requestedSlug = "",
  sourcePath,
  variant = "panel",
  allowSlugEdit = false,
}: Props) {
  const [slug, setSlug] = useState(requestedSlug);
  const [businessName, setBusinessName] = useState("");
  const [contactName, setContactName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  const branded = variant === "admin" || variant === "hub";
  const slugValue = (allowSlugEdit ? slug : requestedSlug).trim().toLowerCase();

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (!slugValue) {
        throw new Error("Choose a shop code");
      }
      await submitEnquiry({
        requested_slug: slugValue,
        business_name: businessName.trim(),
        contact_name: contactName.trim(),
        phone: phone.trim(),
        email: email.trim() || undefined,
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
      <div className={branded ? "admin-login-form" : undefined}>
        {branded ? (
          <>
            <span className="login-form-kicker">Sent</span>
            <h2>Thanks — we got it.</h2>
            <p className="login-intro">
              Our team will reach out about <strong>{slugValue}</strong>.meelmate.in
              shortly.
            </p>
          </>
        ) : (
          <>
            <h1>Enquiry sent</h1>
            <p className="muted">
              We will contact you about <code>{slugValue}</code> soon.
            </p>
          </>
        )}
      </div>
    );
  }

  const formClass = branded ? "admin-login-form" : undefined;

  return (
    <form className={formClass} onSubmit={onSubmit} aria-busy={busy}>
      {variant === "hub" ? (
        <>
          <span className="login-form-kicker">New shop</span>
          <h2>Request your shop</h2>
          <p className="login-intro">
            Tell us about your restaurant. We will set up your MeelMate workspace
            and reply soon.
          </p>
        </>
      ) : variant === "admin" ? (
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
      {allowSlugEdit ? (
        <div className="field">
          <label htmlFor="enq-slug">Desired shop code</label>
          <input
            id="enq-slug"
            value={slug}
            onChange={(e) => setSlug(e.target.value)}
            placeholder="e.g. democafe"
            autoCapitalize="none"
            spellCheck={false}
            autoComplete="organization"
            required
          />
        </div>
      ) : null}
      <div className="field">
        <label htmlFor="enq-business">Restaurant / business name</label>
        <input
          id="enq-business"
          value={businessName}
          onChange={(e) => setBusinessName(e.target.value)}
          placeholder="e.g. Demo Cafe"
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
          placeholder="e.g. Meera Nair"
          required
          autoComplete="name"
        />
      </div>
      <div className="field">
        <label htmlFor="enq-phone">Phone number</label>
        <input
          id="enq-phone"
          type="tel"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          placeholder="e.g. 98470 12345"
          required
          autoComplete="tel"
        />
      </div>
      <div className="field">
        <label htmlFor="enq-email">Email (optional)</label>
        <input
          id="enq-email"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="e.g. hello@democafe.in"
          autoComplete="email"
        />
      </div>
      <div className="field">
        <label htmlFor="enq-message">Message (optional)</label>
        <textarea
          id="enq-message"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="e.g. Lunch and dinner, one counter and a kitchen tablet"
          rows={3}
        />
      </div>
      <button
        className={branded ? "btn login-submit" : "btn btn-primary"}
        type="submit"
        disabled={busy}
        style={variant === "panel" ? { width: "100%" } : undefined}
      >
        {busy ? "Sending…" : variant === "hub" ? "Send request" : "Submit enquiry"}
      </button>
    </form>
  );
}

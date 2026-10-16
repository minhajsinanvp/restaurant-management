import type { ReactNode } from "react";

import "@/styles/status-page.css";

type Action = { label: string; href: string } | { label: string; onClick: () => void };

export type StatusPageProps = {
  /** Small label above the title, e.g. "404" or "Error". */
  eyebrow?: string;
  title: string;
  message: ReactNode;
  /** Support reference (API request id or server digest). */
  reference?: string | null;
  primary?: Action;
  secondary?: Action;
  tone?: "light" | "dark";
  /** Extra content between the message and the actions. */
  children?: ReactNode;
};

function ActionControl({ action, variant }: { action: Action; variant: "primary" | "secondary" }) {
  const className = `status-page__btn status-page__btn--${variant}`;
  if ("onClick" in action) {
    return (
      <button type="button" className={className} onClick={action.onClick}>
        {action.label}
      </button>
    );
  }
  // A full page load is deliberate: it resets whatever client state just crashed.
  return (
    <a className={className} href={action.href}>
      {action.label}
    </a>
  );
}

/**
 * Friendly full-page state for error / not-found / offline screens.
 * No stack traces; only a support reference when we have one.
 */
export function StatusPage({
  eyebrow,
  title,
  message,
  reference,
  primary,
  secondary,
  tone = "light",
  children,
}: StatusPageProps) {
  return (
    <main className="status-page" data-tone={tone}>
      <section className="status-page__card" aria-labelledby="status-page-title">
        {/* eslint-disable-next-line @next/next/no-img-element -- tiny static icon, works when the image optimiser is down */}
        <img className="status-page__mark" src="/icons/icon-192.png" alt="" width={56} height={56} />
        {eyebrow ? <p className="status-page__eyebrow">{eyebrow}</p> : null}
        <h1 id="status-page-title" className="status-page__title">
          {title}
        </h1>
        <div className="status-page__message">{message}</div>
        {children}
        {primary || secondary ? (
          <div className="status-page__actions">
            {primary ? <ActionControl action={primary} variant="primary" /> : null}
            {secondary ? <ActionControl action={secondary} variant="secondary" /> : null}
          </div>
        ) : null}
        {reference ? (
          <p className="status-page__ref">
            Support reference: <code>{reference}</code>
          </p>
        ) : null}
      </section>
    </main>
  );
}

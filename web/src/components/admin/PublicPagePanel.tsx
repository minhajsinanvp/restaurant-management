"use client";

import { type FormEvent, useState } from "react";

import { ApiError } from "@/lib/admin/api";
import {
  DEFAULT_SHOP_ACCENT,
  PUBLIC_PAGE_LIMITS,
  publicPageChanges,
  publicPageDraft,
  publicPageDraftErrors,
  publicPageHref,
  publicPageServerErrors,
  type PublicPageDraft,
  type PublicPageDraftKey,
} from "@/lib/shopPage";
import { fieldErrorsFrom, type PublicPageSettings } from "@/lib/shopProfile";
import { tenantBaseDomain, tenantOrigin } from "@/lib/tenantHost";

type Saved = { public_page?: PublicPageSettings };
type FieldKey = PublicPageDraftKey | "enabled";

/**
 * Admin → Shop profile → **Public page** (shop-page.md). Same pattern as "Counter tokens":
 * the publish switch saves on change; the page content saves with its own button, sending
 * only `{ public_page: { changed keys } }` so unsaved edits elsewhere on the page stay put.
 */
export function PublicPagePanel({
  settings,
  slug,
  canEdit,
  save,
  onSaved,
}: {
  settings: PublicPageSettings;
  /** Shop code (session slug or host subdomain); null hides the address and the link. */
  slug: string | null;
  canEdit: boolean;
  /** `PATCH /tenant/settings/` with `{ public_page }`; resolves to the saved settings. */
  save: (body: { public_page: Partial<PublicPageSettings> }) => Promise<Saved>;
  /** Apply the saved page settings to the page. */
  onSaved: (page: PublicPageSettings) => void;
}) {
  const [draft, setDraft] = useState<PublicPageDraft>(() => publicPageDraft(settings));
  const [touched, setTouched] = useState<Partial<Record<FieldKey, boolean>>>({});
  const [serverErrors, setServerErrors] = useState<Partial<Record<FieldKey, string>>>({});
  const [toggleBusy, setToggleBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const enabled = settings.enabled === true;
  const host = slug ? `${slug}.${tenantBaseDomain() ?? "meelmate.in"}` : null;
  const href = slug ? publicPageHref(slug, tenantOrigin(slug)) : null;
  const clientErrors = publicPageDraftErrors(draft);
  const errorFor = (k: PublicPageDraftKey) => (touched[k] ? clientErrors[k] : undefined) || serverErrors[k];
  const disabled = !canEdit || busy;

  function set<K extends PublicPageDraftKey>(k: K, v: PublicPageDraft[K]) {
    setDraft((d) => ({ ...d, [k]: v }));
    setServerErrors((s) => {
      if (!s[k]) return s;
      const copy = { ...s };
      delete copy[k];
      return copy;
    });
    setNote(null);
  }

  /** Save → apply to the parent. Returns the saved settings, or null when the save failed. */
  async function send(body: Partial<PublicPageSettings>): Promise<PublicPageSettings | null> {
    try {
      const data = await save({ public_page: body });
      const page = data.public_page ?? { ...settings, ...body };
      onSaved(page);
      return page;
    } catch (err) {
      if (err instanceof ApiError) {
        const { fields, general } = publicPageServerErrors(fieldErrorsFrom(err.details));
        setServerErrors(fields);
        setError(Object.keys(fields).length ? general || "Please fix the highlighted fields" : general || err.message);
      } else {
        setError("Could not save — check your connection");
      }
      return null;
    }
  }

  async function toggle() {
    if (toggleBusy || !canEdit) return;
    setToggleBusy(true);
    setError(null);
    setNote(null);
    const page = await send({ enabled: !enabled });
    if (page) {
      setNote(
        page.enabled
          ? `On — ${host ?? "your shop address"} shows this page within a minute. Staff use “Staff login” at the bottom.`
          : `Off — within a minute, ${host ?? "your shop address"} opens staff login again.`,
      );
    }
    setToggleBusy(false);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy || !canEdit) return;
    setTouched({ tagline: true, about: true, hours: true, instagram: true, maps_url: true, accent: true });
    setError(null);
    setNote(null);
    if (Object.keys(clientErrors).length) {
      setError("Please fix the highlighted fields");
      return;
    }
    const changes = publicPageChanges(publicPageDraft(settings), draft);
    if (Object.keys(changes).length === 0) {
      setNote("Nothing to save");
      return;
    }
    setBusy(true);
    const page = await send(changes);
    if (page) {
      setDraft(publicPageDraft(page));
      setTouched({});
      setServerErrors({});
      setNote(page.enabled ? "Saved — the page shows the change within a minute." : "Saved.");
    }
    setBusy(false);
  }

  const textField = (
    k: "tagline" | "hours" | "instagram" | "maps_url",
    label: string,
    opts: { placeholder?: string; hint?: string; maxLength?: number; inputMode?: "url" | "text" } = {},
  ) => {
    const err = errorFor(k);
    const id = `pp-${k}`;
    return (
      <div className={`field${err ? " has-error" : ""}`}>
        <label htmlFor={id}>{label}</label>
        <input
          id={id}
          type={opts.inputMode === "url" ? "url" : "text"}
          inputMode={opts.inputMode}
          value={draft[k]}
          onChange={(e) => set(k, e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, [k]: true }))}
          placeholder={opts.placeholder}
          maxLength={opts.maxLength}
          disabled={disabled}
          aria-invalid={!!err}
          aria-describedby={err ? `${id}-err` : opts.hint ? `${id}-hint` : undefined}
          autoComplete="off"
          spellCheck={k === "tagline" || k === "hours"}
        />
        {err ? (
          <p className="sp-error" id={`${id}-err`} role="alert">
            {err}
          </p>
        ) : opts.hint ? (
          <p className="sp-hint" id={`${id}-hint`}>
            {opts.hint}
          </p>
        ) : null}
      </div>
    );
  };

  const aboutErr = errorFor("about");
  const accentErr = errorFor("accent");

  return (
    <section className="panel sp-packing sp-public" aria-labelledby="sp-public-title">
      <h2 id="sp-public-title">Public page</h2>
      <p className="sp-hint sp-public__intro">
        A simple page for customers: your name, hours, address, map, Instagram and a view-only menu
        from your live items.
      </p>

      <label className={`sp-toggle${enabled ? " is-on" : ""}`}>
        <input
          type="checkbox"
          checked={enabled}
          disabled={!canEdit || toggleBusy}
          onChange={() => void toggle()}
          aria-describedby="sp-public-hint"
        />
        <span>
          <strong>Show public page{host ? ` at ${host}` : ""}</strong>
          <span className="sp-hint" id="sp-public-hint">
            When off, your shop address opens staff login. When on, it shows this page and staff use
            the “Staff login” link at the bottom.
          </span>
        </span>
      </label>

      {href ? (
        enabled ? (
          <p className="sp-public__view">
            <a className="btn btn-secondary" href={href} target="_blank" rel="noopener noreferrer">
              View page<span className="sr-only"> (opens in a new tab)</span>
            </a>
            <span className="sp-hint">Changes show on the page within a minute.</span>
          </p>
        ) : (
          <p className="sp-hint sp-public__view">Turn the page on to see it.</p>
        )
      ) : null}

      <form className="sp-public__form" onSubmit={(e) => void onSubmit(e)} noValidate>
        <div className="sp-grid">
          {textField("tagline", "Tagline", {
            placeholder: "Tasty bites & fresh brews",
            maxLength: PUBLIC_PAGE_LIMITS.tagline,
            hint: "One line under your shop name.",
          })}
          {textField("hours", "Opening hours", {
            placeholder: "Every day · 4 pm – 12 am",
            maxLength: PUBLIC_PAGE_LIMITS.hours,
            hint: "Shown as you type it.",
          })}
        </div>

        <div className={`field${aboutErr ? " has-error" : ""}`}>
          <label htmlFor="pp-about">About your shop</label>
          <textarea
            id="pp-about"
            rows={4}
            maxLength={PUBLIC_PAGE_LIMITS.about}
            value={draft.about}
            onChange={(e) => set("about", e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, about: true }))}
            placeholder="A garden café where friends meet over chaya and evening snacks…"
            disabled={disabled}
            aria-invalid={!!aboutErr}
            aria-describedby={aboutErr ? "pp-about-err" : "pp-about-hint"}
          />
          {aboutErr ? (
            <p className="sp-error" id="pp-about-err" role="alert">
              {aboutErr}
            </p>
          ) : (
            <p className="sp-hint" id="pp-about-hint">
              Plain text; line breaks are kept. {draft.about.length}/{PUBLIC_PAGE_LIMITS.about}
            </p>
          )}
        </div>

        <div className="sp-grid">
          {textField("instagram", "Instagram", {
            placeholder: "yourshop",
            hint: "Your handle, or paste your profile link.",
          })}
          {textField("maps_url", "Google Maps link", {
            placeholder: "https://maps.app.goo.gl/…",
            inputMode: "url",
            maxLength: PUBLIC_PAGE_LIMITS.maps_url,
            hint: "In Google Maps: Share → Copy link. Opens as “Directions”.",
          })}
        </div>

        <div className="sp-public__row">
          <label className="sp-public__check">
            <input
              type="checkbox"
              checked={draft.show_prices}
              onChange={(e) => set("show_prices", e.target.checked)}
              disabled={disabled}
            />
            <span>Show prices on the menu</span>
          </label>

          <div className={`field sp-public__accent${accentErr ? " has-error" : ""}`}>
            <label htmlFor="pp-accent">Brand colour</label>
            <div className="sp-public__accent-row">
              <input
                id="pp-accent"
                type="color"
                value={(draft.accent || DEFAULT_SHOP_ACCENT).toLowerCase()}
                onChange={(e) => set("accent", e.target.value.toUpperCase())}
                disabled={disabled}
                aria-invalid={!!accentErr}
                aria-describedby={accentErr ? "pp-accent-err" : "pp-accent-hint"}
              />
              <span className="sp-public__accent-value" id="pp-accent-hint">
                {draft.accent || "Default (coffee brown)"}
              </span>
              {draft.accent && canEdit ? (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => set("accent", "")}
                  disabled={busy}
                >
                  Use default
                </button>
              ) : null}
            </div>
            {accentErr ? (
              <p className="sp-error" id="pp-accent-err" role="alert">
                {accentErr}
              </p>
            ) : null}
          </div>
        </div>

        {canEdit ? (
          <div className="sp-public__actions">
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Saving…" : "Save public page"}
            </button>
          </div>
        ) : null}
      </form>

      {error ? (
        <p className="sp-error" role="alert">
          {error}
        </p>
      ) : note ? (
        <p className="sp-hint" role="status">
          {note}
        </p>
      ) : null}
    </section>
  );
}

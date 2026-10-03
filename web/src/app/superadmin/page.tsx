"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";

import { PlanModulesPanel } from "@/components/admin/PlanModulesPanel";
import { api, ApiError } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { clearOpsSession } from "@/lib/admin/ops-session";
import {
  DEFAULT_TRIAL_DAYS,
  PRESETS,
  inferPreset,
  presetLabel,
  type ModuleKey,
} from "@/lib/admin/planModules";
import { formatDateTime } from "@/lib/datetime";
import { staffLabel } from "@/lib/staffLabel";
import { useOpsSession } from "@/lib/admin/useOpsSession";
import { tenantBaseDomain, tenantOrigin } from "@/lib/tenantHost";

function shopHost(
  slug: string,
  extras?: Partial<{ subdomain: string; domain: string; url: string }>,
) {
  const subdomain = extras?.subdomain || slug;
  const domain = extras?.domain || tenantBaseDomain() || "meelmate.in";
  const url = extras?.url || `https://${subdomain}.${domain}`;
  return { subdomain, domain, url };
}

type ShopHost = {
  subdomain: string;
  domain: string;
  url: string;
};

type ShopRow = {
  id: string;
  slug: string;
  name: string;
  status: string;
  owner_email: string | null;
  owner_username: string | null;
  days_left: number | null;
  trial_days?: number | null;
  trial_ends_at: string | null;
  created_at: string;
  print_agent_token?: string | null;
  features?: string[];
  preset?: string;
} & Partial<ShopHost>;

type Created = {
  tenant: ShopRow;
  login: {
    shop_code: string;
    username?: string;
    email: string;
    password: string;
  } & Partial<ShopHost>;
  seed?: {
    tables_added: number;
    menu_items: number;
    menu_variants?: number;
    categories?: number;
    stock_added: number;
    stock_items?: number;
    recipes_linked?: number;
    recipe_components?: number;
    staff: { username?: string; email: string; password: string; role: string }[];
  };
  cleared?: {
    menu_items: number;
    menu_variants: number;
    categories: number;
    tables: number;
    stock_items: number;
    recipe_components?: number;
    suppliers: number;
    staff: number;
  };
};

type EnquiryRow = {
  id: string;
  requested_slug: string;
  business_name: string;
  contact_name: string;
  email: string;
  phone: string;
  message: string;
  source_path: string;
  status: "new" | "contacted" | "converted" | "closed";
  created_at: string;
};

const ENQUIRY_STATUSES: EnquiryRow["status"][] = [
  "new",
  "contacted",
  "converted",
  "closed",
];

export default function OpsHomePage() {
  const router = useRouter();
  const session = useOpsSession();
  const [shops, setShops] = useState<ShopRow[]>([]);
  const [enquiries, setEnquiries] = useState<EnquiryRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [ownerUsername, setOwnerUsername] = useState("owner");
  const [ownerEmail, setOwnerEmail] = useState("");
  const [password, setPassword] = useState("");
  const [trialDays, setTrialDays] = useState(String(DEFAULT_TRIAL_DAYS));
  const [modules, setModules] = useState<Set<ModuleKey>>(
    () => new Set(PRESETS.small),
  );
  const [editShop, setEditShop] = useState<ShopRow | null>(null);
  const [editModules, setEditModules] = useState<Set<ModuleKey>>(new Set());
  const [editTrialDays, setEditTrialDays] = useState(String(DEFAULT_TRIAL_DAYS));
  const [created, setCreated] = useState<Created | null>(null);

  const load = useCallback(async () => {
    try {
      const [rows, leads] = await Promise.all([
        api<ShopRow[]>("/ops/tenants/", { sessionKind: "ops", slug: null }),
        api<EnquiryRow[]>("/ops/enquiries/", { sessionKind: "ops", slug: null }),
      ]);
      setShops(rows);
      setEnquiries(leads);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load shops");
    }
  }, []);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/superadmin/login");
      return;
    }
    void load();
  }, [session.ready, session.token, router, load]);

  async function setEnquiryStatus(row: EnquiryRow, status: EnquiryRow["status"]) {
    setBusy(true);
    setError(null);
    try {
      const updated = await api<EnquiryRow>(`/ops/enquiries/${row.id}/`, {
        method: "PATCH",
        sessionKind: "ops",
        slug: null,
        body: { status },
      });
      setEnquiries((prev) => prev.map((e) => (e.id === updated.id ? updated : e)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update enquiry");
    } finally {
      setBusy(false);
    }
  }

  function prefillFromEnquiry(row: EnquiryRow) {
    setName(row.business_name);
    setSlug(row.requested_slug);
    setOwnerEmail(row.email);
    setOwnerUsername("owner");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const days = Number.parseInt(trialDays, 10);
      if (!Number.isFinite(days) || days < 1 || days > 365) {
        throw new ApiError(400, "validation_error", "Trial days must be between 1 and 365");
      }
      const body: Record<string, unknown> = {
        name: name.trim(),
        slug: slug.trim().toLowerCase(),
        owner_username: ownerUsername.trim().toLowerCase(),
        owner_email: ownerEmail.trim().toLowerCase(),
        preset: inferPreset(modules),
        features: [...modules],
        trial_days: days,
      };
      if (password.trim()) body.password = password.trim();
      const data = await api<Created>("/ops/tenants/", {
        method: "POST",
        sessionKind: "ops",
        slug: null,
        body,
      });
      setCreated(data);
      setName("");
      setSlug("");
      setOwnerUsername("owner");
      setOwnerEmail("");
      setPassword("");
      setTrialDays(String(DEFAULT_TRIAL_DAYS));
      setModules(new Set(PRESETS.small));
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  function openModulesEditor(shop: ShopRow) {
    const keys = (shop.features || []) as ModuleKey[];
    setEditShop(shop);
    setEditModules(new Set(keys.length ? keys : PRESETS.small));
    setEditTrialDays(String(shop.days_left ?? shop.trial_days ?? DEFAULT_TRIAL_DAYS));
  }

  async function saveShopModules() {
    if (!editShop) return;
    setBusy(true);
    setError(null);
    try {
      const days = Number.parseInt(editTrialDays, 10);
      if (!Number.isFinite(days) || days < 1 || days > 365) {
        throw new ApiError(400, "validation_error", "Trial days must be between 1 and 365");
      }
      await api(`/ops/tenants/${editShop.id}/features/`, {
        method: "PATCH",
        sessionKind: "ops",
        slug: null,
        body: { features: [...editModules] },
      });
      await api(`/ops/tenants/${editShop.id}/`, {
        method: "PATCH",
        sessionKind: "ops",
        slug: null,
        body: { trial_days: days },
      });
      setEditShop(null);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update shop");
    } finally {
      setBusy(false);
    }
  }

  async function loadDemo(shop: ShopRow) {
    setBusy(true);
    setError(null);
    try {
      const data = await api<{ seed: Created["seed"] }>(`/ops/tenants/${shop.id}/seed/`, {
        method: "POST",
        sessionKind: "ops",
        slug: null,
        body: {},
      });
      setCreated({
        tenant: shop,
        login: {
          shop_code: shop.slug,
          username: shop.owner_username || "",
          email: shop.owner_email || "",
          password: "(unchanged)",
        },
        seed: data.seed,
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Seed failed");
    } finally {
      setBusy(false);
    }
  }

  async function clearDemo(shop: ShopRow) {
    if (
      !window.confirm(
        `Clear Kerala demo on ${shop.name} (${shop.slug})?\n\nRemoves demo categories, menu items, recipes, tables, stock, supplier, and cashier/kitchen/waiter. Owner login stays.`,
      )
    ) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const data = await api<{ cleared: NonNullable<Created["cleared"]> }>(
        `/ops/tenants/${shop.id}/clear-demo/`,
        {
          method: "POST",
          sessionKind: "ops",
          slug: null,
          body: {},
        },
      );
      setCreated({
        tenant: shop,
        login: {
          shop_code: shop.slug,
          username: shop.owner_username || "",
          email: shop.owner_email || "",
          password: "(unchanged)",
        },
        cleared: data.cleared,
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Clear demo failed");
    } finally {
      setBusy(false);
    }
  }

  async function resetPassword(shop: ShopRow) {
    const next = window.prompt(
      `New password for ${shop.owner_username || shop.owner_email || shop.slug} (blank = generate)`,
    );
    if (next === null) return;
    setBusy(true);
    try {
      const data = await api<{ login: Created["login"] }>(
        `/ops/tenants/${shop.id}/owner-password/`,
        {
          method: "POST",
          sessionKind: "ops",
          slug: null,
          body: next.trim() ? { password: next.trim() } : {},
        },
      );
      setCreated({ tenant: shop, login: data.login });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Reset failed");
    } finally {
      setBusy(false);
    }
  }

  function logout() {
    clearOpsSession();
    router.replace("/superadmin/login");
  }

  if (!session.ready || !session.token) {
    return <div className="login-stage muted">Loading…</div>;
  }

  const previewSlug = slug.trim().toLowerCase() || "harbor";
  const previewHost = shopHost(previewSlug);
  const createdHost = created
    ? shopHost(created.login.shop_code, created.login)
    : null;
  const shopCode = created?.login.shop_code || "";
  const tenantAdminOrigin = shopCode ? tenantOrigin(shopCode) : null;
  const ownerLoginHref = created
    ? tenantAdminOrigin
      ? `${tenantAdminOrigin}/admin/login?username=${encodeURIComponent(created.login.username || created.login.email)}`
      : `/admin/login?slug=${encodeURIComponent(created.login.shop_code)}&username=${encodeURIComponent(created.login.username || created.login.email)}`
    : "";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>MeelMate ops</strong>
            <span>{staffLabel(session.user)}</span>
          </div>
        </div>
        <nav className="nav">
          <Link href="/superadmin" className="is-active">
            Shops
          </Link>
          <Link href="/superadmin/printer">Printer</Link>
          <button type="button" className="btn btn-ghost" onClick={logout}>
            Sign out
          </button>
        </nav>
      </header>

      <main className="main">
        <section className="panel">
          <h1>New trial shop</h1>
          <p className="muted">
            Default {DEFAULT_TRIAL_DAYS}-day trial (customizable below) plus Kerala demo:
            categories, menu, tables, stock, and cashier / kitchen / waiter.
            Use Clear Kerala demo to wipe the pack without deleting the shop.
            Staff password <code>pass12345</code>.
          </p>
          {error ? <div className="error">{error}</div> : null}
          <form onSubmit={onCreate}>
            <div className="form-row">
              <div className="field">
                <label htmlFor="shop-name">Shop name</label>
                <input
                  id="shop-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Harbor Cafe"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="shop-slug">Shop code</label>
                <input
                  id="shop-slug"
                  value={slug}
                  onChange={(e) => setSlug(e.target.value)}
                  placeholder="harbor"
                  autoComplete="off"
                />
              </div>
            </div>
            <div className="form-row">
              <div className="field">
                <label htmlFor="shop-subdomain">Subdomain</label>
                <input id="shop-subdomain" value={previewHost.subdomain} readOnly />
              </div>
              <div className="field">
                <label htmlFor="shop-domain">Domain</label>
                <input id="shop-domain" value={previewHost.domain} readOnly />
              </div>
            </div>
            <div className="field">
              <label htmlFor="shop-url">Shop URL</label>
              <input id="shop-url" value={previewHost.url} readOnly />
            </div>
            <div className="form-row">
              <div className="field">
                <label htmlFor="owner-username">Owner username</label>
                <input
                  id="owner-username"
                  type="text"
                  value={ownerUsername}
                  onChange={(e) => setOwnerUsername(e.target.value)}
                  placeholder="owner"
                  autoComplete="off"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="owner-email">Owner email</label>
                <input
                  id="owner-email"
                  type="email"
                  value={ownerEmail}
                  onChange={(e) => setOwnerEmail(e.target.value)}
                  placeholder="owner@harbor.test"
                  required
                />
              </div>
            </div>
            <div className="form-row">
              <div className="field">
                <label htmlFor="owner-pass">Owner password (optional)</label>
                <input
                  id="owner-pass"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Leave blank to generate"
                  autoComplete="new-password"
                />
              </div>
              <div className="field">
                <label htmlFor="trial-days">Trial days</label>
                <input
                  id="trial-days"
                  type="number"
                  min={1}
                  max={365}
                  value={trialDays}
                  onChange={(e) => setTrialDays(e.target.value)}
                  placeholder={String(DEFAULT_TRIAL_DAYS)}
                  required
                />
              </div>
            </div>
            <div className="field">
              <label>Plan modules</label>
              <PlanModulesPanel
                enabled={modules}
                onChange={setModules}
                lockSmallRequired
                idPrefix="create-mod"
              />
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? "Creating…" : "Create trial shop"}
            </button>
          </form>
        </section>

        {editShop ? (
          <section className="panel" style={{ marginTop: "1rem" }}>
            <h2>
              Modules &amp; trial — {editShop.name}{" "}
              <code>{editShop.slug}</code>
            </h2>
            <div className="field">
              <label htmlFor="edit-trial-days">Trial days (from now)</label>
              <input
                id="edit-trial-days"
                type="number"
                min={1}
                max={365}
                value={editTrialDays}
                onChange={(e) => setEditTrialDays(e.target.value)}
              />
            </div>
            <PlanModulesPanel
              enabled={editModules}
              onChange={setEditModules}
              idPrefix="edit-mod"
            />
            <div style={{ marginTop: "0.75rem", display: "flex", gap: "0.5rem" }}>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() => void saveShopModules()}
              >
                {busy ? "Saving…" : "Save modules & trial"}
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={() => setEditShop(null)}
              >
                Cancel
              </button>
            </div>
          </section>
        ) : null}

        {created ? (
          <section className="panel" style={{ marginTop: "1rem" }}>
            <h2>Give this to the shop owner</h2>
            <p className="muted">Password is shown once. Copy it — do not retype (0 and O look alike).</p>
            <dl className="cred-list">
              <div>
                <dt>Shop code</dt>
                <dd>
                  <code>{created.login.shop_code}</code>
                </dd>
              </div>
              <div>
                <dt>Subdomain</dt>
                <dd>
                  <code>{createdHost?.subdomain}</code>
                </dd>
              </div>
              <div>
                <dt>Domain</dt>
                <dd>
                  <code>{createdHost?.domain}</code>
                </dd>
              </div>
              <div>
                <dt>Shop URL</dt>
                <dd>
                  <code>{createdHost?.url}</code>
                </dd>
              </div>
              <div>
                <dt>Username</dt>
                <dd>
                  <code>{created.login.username || "—"}</code>
                </dd>
              </div>
              <div>
                <dt>Email</dt>
                <dd>
                  <code>{created.login.email}</code>
                </dd>
              </div>
              <div>
                <dt>Password</dt>
                <dd>
                  <code>{created.login.password}</code>
                </dd>
              </div>
            </dl>
            <p className="muted">
              Print agent token: open{" "}
              <Link href="/superadmin/printer">Printer</Link> → Create token for
              this shop (not shown to the cafe owner).
            </p>
            <p>
              <a className="btn btn-primary" href={ownerLoginHref}>
                Open shop admin
              </a>
            </p>
            {created.seed ? (
              <p className="muted">
                Demo loaded: {created.seed.categories ?? "—"} categories,{" "}
                {created.seed.menu_items} menu items
                {created.seed.menu_variants != null
                  ? ` (${created.seed.menu_variants} portion prices)`
                  : ""}
                , {created.seed.stock_items ?? created.seed.stock_added} stock
                {created.seed.recipe_components != null
                  ? `, ${created.seed.recipe_components} recipe links`
                  : ""}
                , {created.seed.tables_added} new tables. Staff (password{" "}
                <code>pass12345</code>):{" "}
                {created.seed.staff.map((s) => s.username || s.email).join(" · ")}
              </p>
            ) : null}
            {created.cleared ? (
              <p className="muted">
                Demo cleared: {created.cleared.categories} categories,{" "}
                {created.cleared.menu_items} menu items, {created.cleared.menu_variants}{" "}
                variants, {created.cleared.tables} tables, {created.cleared.stock_items}{" "}
                stock
                {created.cleared.recipe_components != null
                  ? `, ${created.cleared.recipe_components} recipes`
                  : ""}
                , {created.cleared.staff} demo staff.
              </p>
            ) : null}
          </section>
        ) : null}

        <section className="panel" style={{ marginTop: "1rem" }}>
          <h2>New shop enquiries</h2>
          <p className="muted">
            Submitted when someone opens a cafe subdomain that is not provisioned yet.
          </p>
          {enquiries.length === 0 ? (
            <p className="muted">No enquiries yet.</p>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Subdomain</th>
                  <th>Business</th>
                  <th>Contact</th>
                  <th>Message</th>
                  <th>Status</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {enquiries.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <span className="muted">
                        {formatDateTime(row.created_at)}
                      </span>
                    </td>
                    <td>
                      <code>{row.requested_slug}</code>
                    </td>
                    <td>{row.business_name}</td>
                    <td>
                      <strong>{row.contact_name}</strong>
                      <br />
                      <span className="muted">{row.phone}</span>
                      {row.email ? (
                        <>
                          <br />
                          <span className="muted">{row.email}</span>
                        </>
                      ) : null}
                    </td>
                    <td style={{ maxWidth: 220 }}>
                      {row.message || <span className="muted">—</span>}
                    </td>
                    <td>
                      <select
                        value={row.status}
                        disabled={busy}
                        onChange={(e) =>
                          setEnquiryStatus(row, e.target.value as EnquiryRow["status"])
                        }
                      >
                        {ENQUIRY_STATUSES.map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => prefillFromEnquiry(row)}
                      >
                        Prefill create
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="panel" style={{ marginTop: "1rem" }}>
          <h2>Shops</h2>
          {shops.length === 0 ? (
            <p className="muted">No shops yet.</p>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Code</th>
                  <th>Subdomain</th>
                  <th>Domain</th>
                  <th>URL</th>
                  <th>Name</th>
                  <th>Status</th>
                  <th>Plan</th>
                  <th>Owner</th>
                  <th>Trial</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {shops.map((shop) => {
                  const host = shopHost(shop.slug, shop);
                  return (
                  <tr key={shop.id}>
                    <td>
                      <code>{shop.slug}</code>
                    </td>
                    <td>
                      <code>{host.subdomain}</code>
                    </td>
                    <td>
                      <code>{host.domain}</code>
                    </td>
                    <td>
                      <a href={host.url} target="_blank" rel="noreferrer">
                        {host.url}
                      </a>
                    </td>
                    <td>{shop.name}</td>
                    <td>{shop.status}</td>
                    <td>
                      {presetLabel(shop.preset)}
                      {shop.features?.length ? (
                        <div className="muted" style={{ fontSize: "0.85em" }}>
                          {shop.features.length} modules
                        </div>
                      ) : null}
                    </td>
                    <td>
                      <strong>{shop.owner_username || "—"}</strong>
                      {shop.owner_email ? (
                        <span className="muted"> · {shop.owner_email}</span>
                      ) : null}
                    </td>
                    <td>
                      {shop.days_left != null ? `${shop.days_left}d left` : "—"}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => openModulesEditor(shop)}
                      >
                        Modules
                      </button>{" "}
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => loadDemo(shop)}
                      >
                        Load Kerala demo
                      </button>{" "}
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => clearDemo(shop)}
                      >
                        Clear Kerala demo
                      </button>{" "}
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => resetPassword(shop)}
                      >
                        Reset owner password
                      </button>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </section>
      </main>
    </div>
  );
}

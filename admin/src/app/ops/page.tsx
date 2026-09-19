"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { brand } from "@/lib/brand";
import { clearOpsSession } from "@/lib/ops-session";
import { useOpsSession } from "@/lib/useOpsSession";

type ShopRow = {
  id: string;
  slug: string;
  name: string;
  status: string;
  owner_email: string | null;
  days_left: number | null;
  trial_ends_at: string | null;
  created_at: string;
  print_agent_token?: string | null;
};

type Created = {
  tenant: ShopRow;
  login: { shop_code: string; email: string; password: string };
};

export default function OpsHomePage() {
  const router = useRouter();
  const session = useOpsSession();
  const [shops, setShops] = useState<ShopRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [ownerEmail, setOwnerEmail] = useState("");
  const [password, setPassword] = useState("");
  const [created, setCreated] = useState<Created | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await api<ShopRow[]>("/ops/tenants/", { sessionKind: "ops", slug: null });
      setShops(rows);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load shops");
    }
  }, []);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/ops/login");
      return;
    }
    void load();
  }, [session.ready, session.token, router, load]);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string> = {
        name: name.trim(),
        slug: slug.trim().toLowerCase(),
        owner_email: ownerEmail.trim().toLowerCase(),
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
      setOwnerEmail("");
      setPassword("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function resetPassword(shop: ShopRow) {
    const next = window.prompt(`New password for ${shop.owner_email || shop.slug} (blank = generate)`);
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

  async function copyPrintToken(shop: ShopRow) {
    const token = shop.print_agent_token;
    if (!token) {
      setError("No print token yet — click Mint / show token");
      return;
    }
    try {
      await navigator.clipboard.writeText(token);
      setError(null);
      window.alert(`Copied print token for ${shop.slug}`);
    } catch {
      setError("Could not copy token");
    }
  }

  async function mintOrRotatePrintToken(shop: ShopRow, rotate: boolean) {
    if (
      rotate &&
      !window.confirm(
        `Rotate print token for ${shop.slug}? Cafe Mac config.yaml must be updated.`,
      )
    ) {
      return;
    }
    setBusy(true);
    try {
      const data = await api<{ print_agent_token: string; tenant: ShopRow }>(
        `/ops/tenants/${shop.id}/print-agent-token/`,
        {
          method: "POST",
          sessionKind: "ops",
          slug: null,
          body: { rotate },
        },
      );
      setShops((rows) =>
        rows.map((s) =>
          s.id === shop.id
            ? { ...s, print_agent_token: data.print_agent_token }
            : s,
        ),
      );
      if (created?.tenant.id === shop.id) {
        setCreated({
          ...created,
          tenant: { ...created.tenant, print_agent_token: data.print_agent_token },
        });
      }
      setError(null);
      try {
        await navigator.clipboard.writeText(data.print_agent_token);
      } catch {
        /* ignore */
      }
      window.alert(
        rotate
          ? `New print token for ${shop.slug} (copied if clipboard allowed)`
          : `Print token for ${shop.slug} ready (copied if clipboard allowed)`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Print token failed");
    } finally {
      setBusy(false);
    }
  }

  function logout() {
    clearOpsSession();
    router.replace("/ops/login");
  }

  if (!session.ready || !session.token) {
    return <div className="login-stage muted">Loading…</div>;
  }

  const ownerLoginHref = created
    ? `/login?slug=${encodeURIComponent(created.login.shop_code)}&email=${encodeURIComponent(created.login.email)}`
    : "";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>MeelMate ops</strong>
            <span>{session.user?.email || "—"}</span>
          </div>
        </div>
        <nav className="nav">
          <Link href="/ops" className="is-active">
            Shops
          </Link>
          <button type="button" className="btn btn-ghost" onClick={logout}>
            Sign out
          </button>
        </nav>
      </header>

      <main className="main">
        <section className="panel">
          <h1>New trial shop</h1>
          <p className="muted">
            Creates a 14-day trial, sample menu, and an owner login for shop admin / POS.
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
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? "Creating…" : "Create trial shop"}
            </button>
          </form>
        </section>

        {created ? (
          <section className="panel" style={{ marginTop: "1rem" }}>
            <h2>Give this to the shop owner</h2>
            <p className="muted">Password is shown once. Copy it now.</p>
            <dl className="cred-list">
              <div>
                <dt>Shop code</dt>
                <dd>
                  <code>{created.login.shop_code}</code>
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
              {created.tenant.print_agent_token ? (
                <div>
                  <dt>Print agent token</dt>
                  <dd>
                    <code style={{ wordBreak: "break-all" }}>
                      {created.tenant.print_agent_token}
                    </code>
                    <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                      Paste into cafe Mac <code>config.yaml</code> as{" "}
                      <code>token</code>. Survives owner password resets.
                    </p>
                  </dd>
                </div>
              ) : null}
            </dl>
            <p>
              <Link className="btn btn-primary" href={ownerLoginHref}>
                Open shop admin with this shop
              </Link>
            </p>
          </section>
        ) : null}

        <section className="panel" style={{ marginTop: "1rem" }}>
          <h2>Shops</h2>
          {shops.length === 0 ? (
            <p className="muted">No shops yet.</p>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Code</th>
                  <th>Name</th>
                  <th>Status</th>
                  <th>Owner</th>
                  <th>Trial</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {shops.map((shop) => (
                  <tr key={shop.id}>
                    <td>
                      <code>{shop.slug}</code>
                    </td>
                    <td>{shop.name}</td>
                    <td>{shop.status}</td>
                    <td>{shop.owner_email || "—"}</td>
                    <td>
                      {shop.days_left != null ? `${shop.days_left}d left` : "—"}
                    </td>
                    <td>
                      <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          disabled={busy}
                          onClick={() => resetPassword(shop)}
                        >
                          Reset owner password
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          disabled={busy}
                          onClick={() => void copyPrintToken(shop)}
                        >
                          Copy print token
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          disabled={busy}
                          onClick={() => void mintOrRotatePrintToken(shop, false)}
                        >
                          Mint / show token
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          disabled={busy}
                          onClick={() => void mintOrRotatePrintToken(shop, true)}
                        >
                          Rotate print token
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </main>
    </div>
  );
}

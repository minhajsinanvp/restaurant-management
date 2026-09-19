"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { clearOpsSession } from "@/lib/admin/ops-session";
import { staffLabel } from "@/lib/staffLabel";
import { useOpsSession } from "@/lib/admin/useOpsSession";

type ShopRow = {
  id: string;
  slug: string;
  name: string;
  status: string;
  print_agent_token?: string | null;
  print_agent_confirmed?: boolean;
  print_agent_confirmed_at?: string | null;
};

type TokenAction = "create" | "rotate" | "confirm" | "republish";

export default function SuperadminPrinterPage() {
  const router = useRouter();
  const session = useOpsSession();
  const [shops, setShops] = useState<ShopRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [revealed, setRevealed] = useState<Record<string, string>>({});
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [republishShop, setRepublishShop] = useState<ShopRow | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await api<ShopRow[]>("/ops/tenants/", {
        sessionKind: "ops",
        slug: null,
      });
      setShops(rows);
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

  async function runAction(shop: ShopRow, action: TokenAction) {
    setBusyId(shop.id);
    try {
      const data = await api<{
        print_agent_token: string;
        print_agent_confirmed: boolean;
        tenant: ShopRow;
      }>(`/ops/tenants/${shop.id}/print-agent-token/`, {
        method: "POST",
        sessionKind: "ops",
        slug: null,
        body: { action },
      });
      const token = data.print_agent_token;
      setRevealed((prev) => ({ ...prev, [shop.id]: token }));
      setShops((rows) =>
        rows.map((s) =>
          s.id === shop.id
            ? {
                ...s,
                ...data.tenant,
                print_agent_token: token,
                print_agent_confirmed: data.print_agent_confirmed,
              }
            : s,
        ),
      );
      setError(null);
      setRepublishShop(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Token action failed");
    } finally {
      setBusyId(null);
    }
  }

  async function copyToken(shop: ShopRow) {
    const token = revealed[shop.id] || shop.print_agent_token;
    if (!token) {
      await runAction(shop, "create");
      return;
    }
    try {
      await navigator.clipboard.writeText(token);
      setCopiedId(shop.id);
      window.setTimeout(() => setCopiedId(null), 2000);
      setError(null);
    } catch {
      setError("Could not copy token");
    }
  }

  function logout() {
    clearOpsSession();
    router.replace("/superadmin/login");
  }

  if (!session.ready || !session.token) {
    return <div className="login-stage muted">Loading…</div>;
  }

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
          <Link href="/superadmin">Shops</Link>
          <Link href="/superadmin/printer" className="is-active">
            Printer
          </Link>
          <button type="button" className="btn btn-ghost" onClick={logout}>
            Sign out
          </button>
        </nav>
      </header>

      <main className="main">
        <section className="panel">
          <h1>Printer tokens</h1>
          <p className="muted">
            Create token → put in Mac <code>config.yaml</code> → build app →{" "}
            <strong>Confirm</strong>. After confirm, token is read-only. To change
            it later: <strong>Republish</strong> (cafe must get a new build).
          </p>
          {error ? <div className="error">{error}</div> : null}

          {shops.length === 0 ? (
            <p className="muted">No shops yet. Create one under Shops first.</p>
          ) : (
            <table className="table" style={{ marginTop: "1rem" }}>
              <thead>
                <tr>
                  <th>Shop</th>
                  <th>Status</th>
                  <th>Token</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {shops.map((shop) => {
                  const token = revealed[shop.id] || shop.print_agent_token || "";
                  const confirmed = Boolean(shop.print_agent_confirmed);
                  const busy = busyId === shop.id;
                  return (
                    <tr key={shop.id}>
                      <td>
                        <strong>{shop.name}</strong>
                        <div className="muted">
                          <code>{shop.slug}</code>
                        </div>
                      </td>
                      <td>
                        {confirmed ? (
                          <span>
                            Confirmed
                            {shop.print_agent_confirmed_at ? (
                              <div className="muted" style={{ fontSize: "0.85rem" }}>
                                {format12h(shop.print_agent_confirmed_at)}
                              </div>
                            ) : null}
                          </span>
                        ) : (
                          <span className="muted">Draft</span>
                        )}
                      </td>
                      <td style={{ maxWidth: "22rem" }}>
                        {token ? (
                          <code
                            style={{
                              fontSize: "0.8rem",
                              wordBreak: "break-all",
                            }}
                          >
                            {token}
                          </code>
                        ) : (
                          <span className="muted">Not created</span>
                        )}
                      </td>
                      <td>
                        <div
                          style={{
                            display: "flex",
                            flexWrap: "wrap",
                            gap: "0.35rem",
                          }}
                        >
                          {!confirmed ? (
                            <>
                              <button
                                type="button"
                                className="btn btn-primary"
                                disabled={busy}
                                onClick={() => void runAction(shop, "create")}
                              >
                                {busy ? "…" : token ? "Show token" : "Create token"}
                              </button>
                              <button
                                type="button"
                                className="btn btn-ghost"
                                disabled={busy || !token}
                                onClick={() => void copyToken(shop)}
                              >
                                {copiedId === shop.id ? "Copied" : "Copy"}
                              </button>
                              <button
                                type="button"
                                className="btn btn-ghost"
                                disabled={busy || !token}
                                onClick={() => void runAction(shop, "rotate")}
                              >
                                Rotate
                              </button>
                              <button
                                type="button"
                                className="btn btn-primary"
                                disabled={busy || !token}
                                onClick={() => {
                                  if (
                                    !window.confirm(
                                      `Confirm print token for ${shop.slug}?\n\nOnly confirm after you put this token in config.yaml and built the Mac app. Rotate will be locked until Republish.`,
                                    )
                                  ) {
                                    return;
                                  }
                                  void runAction(shop, "confirm");
                                }}
                              >
                                Confirm
                              </button>
                            </>
                          ) : (
                            <>
                              <button
                                type="button"
                                className="btn btn-ghost"
                                disabled={busy || !token}
                                onClick={() => void copyToken(shop)}
                              >
                                {copiedId === shop.id ? "Copied" : "Copy (read-only)"}
                              </button>
                              <button
                                type="button"
                                className="btn btn-ghost"
                                disabled={busy}
                                onClick={() => setRepublishShop(shop)}
                              >
                                Republish…
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </section>
      </main>

      {republishShop ? (
        <div
          role="dialog"
          aria-modal="true"
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,0.45)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 50,
            padding: "1rem",
          }}
          onClick={() => setRepublishShop(null)}
        >
          <div
            className="panel"
            style={{ maxWidth: "28rem", width: "100%", margin: 0 }}
            onClick={(e) => e.stopPropagation()}
          >
            <h2 style={{ marginTop: 0 }}>Republish print token?</h2>
            <p>
              <strong>{republishShop.name}</strong> (
              <code>{republishShop.slug}</code>) already has a{" "}
              <strong>built MeelMate Print.app</strong> using the current token.
            </p>
            <p className="muted">
              Do <strong>not</strong> republish unless you are sure. After
              republish you can rotate the token — then you must rebuild and
              reinstall the cafe Mac app. The old app will stop printing until
              you do.
            </p>
            <div
              style={{
                display: "flex",
                gap: "0.5rem",
                justifyContent: "flex-end",
                flexWrap: "wrap",
              }}
            >
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setRepublishShop(null)}
              >
                Cancel — keep current
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busyId === republishShop.id}
                onClick={() => void runAction(republishShop, "republish")}
              >
                {busyId === republishShop.id ? "…" : "Unlock for republish"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function format12h(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      second: "2-digit",
      hour12: true,
    });
  } catch {
    return iso;
  }
}

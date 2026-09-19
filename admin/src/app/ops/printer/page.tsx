"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { brand } from "@/lib/brand";
import { clearOpsSession } from "@/lib/ops-session";
import { useOpsSession } from "@/lib/useOpsSession";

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

export default function OpsPrinterPage() {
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
      router.replace("/ops/login");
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
    router.replace("/ops/login");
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
            <span>{session.user?.email || "—"}</span>
          </div>
        </div>
        <nav className="nav">
          <Link href="/ops">Shops</Link>
          <Link href="/ops/printer" className="is-active">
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
            Create → build Mac app → Confirm (locks rotate). Republish unlocks
            for a new build only.
          </p>
          {error ? <div className="error">{error}</div> : null}
          {shops.length === 0 ? (
            <p className="muted">No shops yet.</p>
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
                      <td>{confirmed ? "Confirmed" : "Draft"}</td>
                      <td style={{ maxWidth: "22rem" }}>
                        {token ? (
                          <code style={{ fontSize: "0.8rem", wordBreak: "break-all" }}>
                            {token}
                          </code>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>
                        {!confirmed ? (
                          <>
                            <button
                              type="button"
                              className="btn btn-primary"
                              disabled={busy}
                              onClick={() => void runAction(shop, "create")}
                            >
                              {token ? "Show" : "Create"}
                            </button>{" "}
                            <button
                              type="button"
                              className="btn btn-ghost"
                              disabled={busy || !token}
                              onClick={() => void copyToken(shop)}
                            >
                              {copiedId === shop.id ? "Copied" : "Copy"}
                            </button>{" "}
                            <button
                              type="button"
                              className="btn btn-ghost"
                              disabled={busy || !token}
                              onClick={() => void runAction(shop, "rotate")}
                            >
                              Rotate
                            </button>{" "}
                            <button
                              type="button"
                              className="btn btn-primary"
                              disabled={busy || !token}
                              onClick={() => {
                                if (
                                  !window.confirm(
                                    `Confirm token for ${shop.slug} after building the app?`,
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
                              Copy
                            </button>{" "}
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
            <h2 style={{ marginTop: 0 }}>Republish?</h2>
            <p>
              Cafe already has a built app with this token. Do not unlock unless
              you will rebuild and reinstall.
            </p>
            <div style={{ display: "flex", gap: "0.5rem", justifyContent: "flex-end" }}>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setRepublishShop(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busyId === republishShop.id}
                onClick={() => void runAction(republishShop, "republish")}
              >
                Unlock
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

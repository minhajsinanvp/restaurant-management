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
};

export default function SuperadminPrinterPage() {
  const router = useRouter();
  const session = useOpsSession();
  const [shops, setShops] = useState<ShopRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [revealed, setRevealed] = useState<Record<string, string>>({});
  const [copiedId, setCopiedId] = useState<string | null>(null);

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

  async function mintOrRotate(shop: ShopRow, rotate: boolean) {
    if (
      rotate &&
      !window.confirm(
        `Rotate print token for ${shop.slug}? Update that cafe's config.yaml or printing stops.`,
      )
    ) {
      return;
    }
    setBusyId(shop.id);
    try {
      const data = await api<{ print_agent_token: string }>(
        `/ops/tenants/${shop.id}/print-agent-token/`,
        {
          method: "POST",
          sessionKind: "ops",
          slug: null,
          body: { rotate },
        },
      );
      const token = data.print_agent_token;
      setRevealed((prev) => ({ ...prev, [shop.id]: token }));
      setShops((rows) =>
        rows.map((s) =>
          s.id === shop.id ? { ...s, print_agent_token: token } : s,
        ),
      );
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Token action failed");
    } finally {
      setBusyId(null);
    }
  }

  async function copyToken(shop: ShopRow) {
    const token = revealed[shop.id] || shop.print_agent_token;
    if (!token) {
      await mintOrRotate(shop, false);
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
            Create or copy the shop print-agent token for each cafe Mac{" "}
            <code>config.yaml</code>. Shops do not see this — MeelMate ops only.
            Tokens stay valid when owners change passwords.
          </p>
          {error ? <div className="error">{error}</div> : null}

          {shops.length === 0 ? (
            <p className="muted">No shops yet. Create one under Shops first.</p>
          ) : (
            <table className="table" style={{ marginTop: "1rem" }}>
              <thead>
                <tr>
                  <th>Shop</th>
                  <th>Token</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {shops.map((shop) => {
                  const token = revealed[shop.id] || shop.print_agent_token || "";
                  const busy = busyId === shop.id;
                  return (
                    <tr key={shop.id}>
                      <td>
                        <strong>{shop.name}</strong>
                        <div className="muted">
                          <code>{shop.slug}</code> · {shop.status}
                        </div>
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
                          <span className="muted">Not shown — Create token</span>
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
                          <button
                            type="button"
                            className="btn btn-primary"
                            disabled={busy}
                            onClick={() => void mintOrRotate(shop, false)}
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
                            disabled={busy}
                            onClick={() => void mintOrRotate(shop, true)}
                          >
                            Rotate
                          </button>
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
    </div>
  );
}

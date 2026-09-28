"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { ShopEnquiryForm } from "@/components/ShopEnquiryForm";
import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { getSession, setBranchId, setSession, type PosUser } from "@/lib/pos/session";
import { useHostShopGate } from "@/lib/useHostShopGate";
import {
  consumeSessionHandoff,
  isTenantHost,
  redirectToTenantApp,
  tenantSlugFromHost,
} from "@/lib/tenantHost";

type LoginData = { token: string; user: PosUser };

export default function LoginPage() {
  const router = useRouter();
  const gate = useHostShopGate();
  const [slug, setSlug] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [hideShopCode, setHideShopCode] = useState(false);

  useEffect(() => {
    const fromHost = tenantSlugFromHost();
    if (fromHost) {
      setSlug(fromHost);
      setHideShopCode(true);
    }

    const handoff = consumeSessionHandoff();
    if (handoff) {
      setSession(handoff.slug, handoff.token, handoff.user as PosUser);
      if (handoff.branchId) setBranchId(handoff.branchId);
      router.replace("/pos/floor");
      return;
    }

    if (getSession().token) router.replace("/pos/floor");
  }, [router]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const shop = (tenantSlugFromHost() || slug).trim().toLowerCase();
    try {
      const data = await api<LoginData>("/auth/login/", {
        method: "POST",
        auth: false,
        slug: shop,
        body: { username: username.trim(), password },
      });
      setSession(shop, data.token, data.user);
      let branchId: string | null = null;
      try {
        const me = await api<{ current_branch?: { id: string } | null }>("/tenant/me/", {
          slug: shop,
          token: data.token,
        });
        if (me.current_branch?.id) {
          branchId = me.current_branch.id;
          setBranchId(branchId);
        }
      } catch {
        /* default branch via middleware if header missing */
      }

      if (
        !isTenantHost() &&
        redirectToTenantApp(shop, "/pos/login", {
          slug: shop,
          token: data.token,
          user: data.user,
          branchId,
        })
      ) {
        return;
      }
      router.replace("/pos/floor");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  if (gate.status === "checking") {
    return (
      <div className="login-stage">
        <div className="panel login-card muted">Checking shop…</div>
      </div>
    );
  }

  if (gate.status === "missing") {
    return (
      <div className="login-stage">
        <div className="panel login-card">
          <div className="logo-row" style={{ marginBottom: "1rem" }}>
            <Image src={brand.logoSrc} alt={brand.name} width={48} height={48} priority />
            <div>
              <h1>{brand.name}</h1>
            </div>
          </div>
          <ShopEnquiryForm requestedSlug={gate.slug} sourcePath="/pos/login" />
        </div>
      </div>
    );
  }

  if (gate.status === "error") {
    return (
      <div className="login-stage">
        <div className="panel login-card">
          <div className="error">{gate.message}</div>
        </div>
      </div>
    );
  }

  return (
    <div className="login-stage">
      <form className="panel login-card" onSubmit={onSubmit}>
        <div className="logo-row">
          <Image src={brand.logoSrc} alt={brand.name} width={48} height={48} priority />
          <div>
            <h1>{brand.name}</h1>
            <p className="muted" style={{ margin: 0 }}>
              Staff POS · floor & tickets
              {hideShopCode && slug ? ` · ${slug}` : ""}
            </p>
          </div>
        </div>
        {error ? <div className="error">{error}</div> : null}
        {!hideShopCode ? (
          <div className="field">
            <label htmlFor="slug">Shop Code</label>
            <input
              id="slug"
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
              placeholder="your-shop-code"
              autoComplete="organization"
              required
            />
          </div>
        ) : null}
        <div className="field">
          <label htmlFor="username">Username</label>
          <input
            id="username"
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="cashier"
            autoComplete="username"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Enter your password"
            autoComplete="current-password"
            required
          />
        </div>
        <button className="btn btn-primary" type="submit" disabled={busy} style={{ width: "100%" }}>
          {busy ? "Signing in…" : "Open floor"}
        </button>
      </form>
    </div>
  );
}

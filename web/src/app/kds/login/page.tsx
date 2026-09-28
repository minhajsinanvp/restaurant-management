"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { ShopEnquiryForm } from "@/components/ShopEnquiryForm";
import { api, ApiError } from "@/lib/kds/api";
import { brand } from "@/lib/kds/brand";
import { getSession, setSession, type KdsUser } from "@/lib/kds/session";
import { useHostShopGate } from "@/lib/useHostShopGate";
import {
  consumeSessionHandoff,
  isTenantHost,
  redirectToTenantApp,
  tenantSlugFromHost,
} from "@/lib/tenantHost";

type LoginData = { token: string; user: KdsUser };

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
      setSession(handoff.slug, handoff.token, handoff.user as KdsUser);
      router.replace("/kds/board");
      return;
    }

    if (getSession().token) router.replace("/kds/board");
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

      if (
        !isTenantHost() &&
        redirectToTenantApp(shop, "/kds/login", {
          slug: shop,
          token: data.token,
          user: data.user,
        })
      ) {
        return;
      }
      router.replace("/kds/board");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  if (gate.status === "checking") {
    return (
      <div className="login-stage">
        <div className="panel muted">Checking shop…</div>
      </div>
    );
  }

  if (gate.status === "missing") {
    return (
      <div className="login-stage">
        <div className="panel">
          <div className="brand" style={{ marginBottom: "1rem" }}>
            <Image src={brand.logoSrc} alt="" width={40} height={40} priority />
            <div>
              <h1>{brand.name}</h1>
            </div>
          </div>
          <ShopEnquiryForm requestedSlug={gate.slug} sourcePath="/kds/login" />
        </div>
      </div>
    );
  }

  if (gate.status === "error") {
    return (
      <div className="login-stage">
        <div className="panel">
          <div className="error">{gate.message}</div>
        </div>
      </div>
    );
  }

  return (
    <div className="login-stage">
      <form className="panel" onSubmit={onSubmit}>
        <div className="brand" style={{ marginBottom: "1rem" }}>
          <Image src={brand.logoSrc} alt="" width={40} height={40} priority />
          <div>
            <h1>KDS</h1>
            <p className="muted" style={{ margin: 0 }}>
              Kitchen display
              {hideShopCode && slug ? ` · ${slug}` : ""}
            </p>
          </div>
        </div>
        {error ? <div className="error">{error}</div> : null}
        {!hideShopCode ? (
          <div className="field">
            <label htmlFor="slug">Shop code</label>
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
            placeholder="kitchen"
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
        <button className="btn" type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Open board"}
        </button>
      </form>
    </div>
  );
}

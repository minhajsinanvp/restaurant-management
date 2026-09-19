"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { getSession, setBranchId, setSession, type AdminUser } from "@/lib/admin/session";
import {
  consumeSessionHandoff,
  isTenantHost,
  redirectToTenantApp,
  tenantSlugFromHost,
} from "@/lib/tenantHost";

type LoginData = { token: string; user: AdminUser };

export default function LoginPage() {
  const router = useRouter();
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
      setSession(handoff.slug, handoff.token, handoff.user as AdminUser);
      if (handoff.branchId) setBranchId(handoff.branchId);
      router.replace("/admin");
      return;
    }

    if (getSession().token) router.replace("/admin");
    const q = new URLSearchParams(window.location.search);
    const qSlug = q.get("slug");
    const qUser = q.get("username") || q.get("email");
    if (qSlug && !fromHost) setSlug(qSlug);
    if (qUser) setUsername(qUser);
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
        /* middleware picks default branch without header */
      }

      if (
        !isTenantHost() &&
        redirectToTenantApp(shop, "/admin/login", {
          slug: shop,
          token: data.token,
          user: data.user,
          branchId,
        })
      ) {
        return;
      }
      router.replace("/admin");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-stage">
      <form className="panel login-card" onSubmit={onSubmit}>
        <div className="logo-row">
          <Image src={brand.logoSrc} alt={brand.name} width={48} height={48} priority />
          <div>
            <h1>Shop admin</h1>
            <p className="muted" style={{ margin: 0 }}>
              Tables & menu setup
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
            placeholder="owner"
            autoComplete="username"
            required
          />
          <p className="muted" style={{ margin: "0.25rem 0 0", fontSize: "0.8rem" }}>
            Username first. Email still works if the account has one.
          </p>
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Enter your password"
            autoComplete="off"
            required
          />
        </div>
        <button className="btn btn-primary" type="submit" disabled={busy} style={{ width: "100%" }}>
          {busy ? "Signing in…" : "Open admin"}
        </button>
        {!hideShopCode ? (
          <p className="muted" style={{ marginTop: "1rem" }}>
            MeelMate staff? <Link href="/superadmin/login">Superadmin</Link>
          </p>
        ) : null}
      </form>
    </div>
  );
}

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { consumeAuthNotice } from "@/lib/apiCore";
import {
  ADMIN_MANAGER_ONLY_MESSAGE,
  isKitchenRole,
  isManagerRole,
  KITCHEN_ONLY_KDS_MESSAGE,
} from "@/lib/roles";
import { AdminLoginLayout } from "@/components/admin/AdminLoginLayout";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { ShopEnquiryForm } from "@/components/ShopEnquiryForm";
import { clearSession, getSession, setBranchId, setSession, type AdminUser } from "@/lib/admin/session";
import { useHostShopGate } from "@/lib/useHostShopGate";
import { featuresScope, primeShopFeatures } from "@/lib/shopFeatures";
import { rememberTenantLocale } from "@/lib/tenantLocale";
import { applyHandoffSession, createHandoffCode, redeemHandoffArrival } from "@/lib/handoff";
import {
  isTenantHost,
  redirectToTenantApp,
  tenantOrigin,
  tenantSlugFromHost,
} from "@/lib/tenantHost";

type LoginData = { token: string; user: AdminUser };

export default function LoginPage() {
  const router = useRouter();
  const gate = useHostShopGate();
  const [slug, setSlug] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [hideShopCode, setHideShopCode] = useState(false);

  useEffect(() => {
    const notice = consumeAuthNotice();
    if (notice) setError(notice);
    const fromHost = tenantSlugFromHost();
    if (fromHost) {
      setSlug(fromHost);
      setHideShopCode(true);
    }

    // One-time handoff code (#mmcode=): strip from URL, redeem, role-check, then store.
    void redeemHandoffArrival("admin").then((handoff) => {
      if (handoff.status === "ok") {
        // Replaces any stored session for another user (e.g. owner → manager).
        applyHandoffSession(
          handoff.session,
          {
            clear: clearSession,
            set: (slug, token, user) => setSession(slug, token, user as AdminUser),
            setBranchId,
          },
          "/admin",
        );
        return;
      }
      if (handoff.status === "error") {
        setError(handoff.message);
        return;
      }
      if (getSession().token) router.replace("/admin");
    });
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
      if (!isManagerRole(data.user.role)) {
        setError(
          isKitchenRole(data.user.role)
            ? KITCHEN_ONLY_KDS_MESSAGE
            : ADMIN_MANAGER_ONLY_MESSAGE,
        );
        return;
      }
      setSession(shop, data.token, data.user);
      let branchId: string | null = null;
      try {
        const me = await api<{
          current_branch?: { id: string } | null;
          features?: string[];
          slug?: string;
          timezone?: string;
          currency_code?: string;
        }>("/tenant/me/", {
          slug: shop,
          token: data.token,
        });
        rememberTenantLocale(me);
        // The admin sidebar draws from this answer at once (lib/shopFeatures.ts).
        primeShopFeatures(featuresScope("admin", shop, data.token), shop, me);
        if (me.current_branch?.id) {
          branchId = me.current_branch.id;
          setBranchId(branchId);
        }
      } catch {
        /* middleware picks default branch without header */
      }

      if (!isTenantHost() && tenantOrigin(shop)) {
        // Cafe subdomain: hand the session over with a one-time code, never the token.
        const code = await createHandoffCode({
          slug: shop,
          token: data.token,
          surface: "admin",
          branchId,
        }).catch(() => null);
        if (redirectToTenantApp(shop, "/admin/login", code)) return;
      }
      router.replace("/admin");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  if (gate.status === "checking") {
    return (
      <AdminLoginLayout storyMode="simple">
        <div className="admin-login-form">
          <p className="login-intro muted">Checking shop…</p>
        </div>
      </AdminLoginLayout>
    );
  }

  if (gate.status === "missing") {
    return (
      <AdminLoginLayout storyMode="simple">
        <ShopEnquiryForm
          requestedSlug={gate.slug}
          sourcePath="/admin/login"
          variant="admin"
        />
      </AdminLoginLayout>
    );
  }

  if (gate.status === "error") {
    return (
      <AdminLoginLayout storyMode="simple">
        <div className="admin-login-form">
          <span className="login-form-kicker">SHOP CHECK</span>
          <h2>Could not verify this shop.</h2>
          <p className="login-intro">{gate.message}</p>
          <div className="error" role="alert">
            Refresh the page, or contact MeelMate support.
          </div>
        </div>
      </AdminLoginLayout>
    );
  }

  return (
    <AdminLoginLayout storyMode="simple">
      <form className="admin-login-form" onSubmit={onSubmit} aria-busy={busy}>
        <div className="login-form-icon"><AdminIcon name="restaurant" width={24} height={24} /></div>
        <span className="login-form-kicker">RESTAURANT ADMIN</span>
        <h2>Welcome back.</h2>
        <p className="login-intro">Sign in with your shop code and admin account.</p>
        {hideShopCode && slug ? <div className="login-shop"><AdminIcon name="restaurant" /> {slug}</div> : null}
        {error ? <div className="error" role="alert">{error}</div> : null}
        {!hideShopCode ? (
          <div className="field">
            <label htmlFor="slug">Shop code</label>
            <input
              id="slug"
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
              placeholder="e.g. your-restaurant"
              autoCapitalize="none"
              spellCheck={false}
              autoComplete="organization"
              required
            />
          </div>
        ) : null}
        <div className="field">
          <label htmlFor="username">Username or email</label>
          <input
            id="username"
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="Enter your username or email"
            autoCapitalize="none"
            spellCheck={false}
            autoComplete="username"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <div className="password-input">
            <input
              id="password"
              type={showPassword ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter your password"
              autoComplete="current-password"
              required
            />
            <button type="button" className="password-toggle" onClick={() => setShowPassword(!showPassword)} aria-label={showPassword ? "Hide password" : "Show password"} aria-pressed={showPassword}><AdminIcon name="eye" /></button>
          </div>
        </div>
        <button className="btn login-submit" type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Sign in to admin"}<AdminIcon name="arrow" />
        </button>
        {!hideShopCode ? (
          <p className="login-switch">
            New shop? <Link href="/">Request access</Link>
          </p>
        ) : null}
      </form>
    </AdminLoginLayout>
  );
}


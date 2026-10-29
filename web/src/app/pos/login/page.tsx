"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminLoginLayout } from "@/components/admin/AdminLoginLayout";
import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import { ShopEnquiryForm } from "@/components/ShopEnquiryForm";
import { APP_MODULE, hasPlanFeature } from "@/lib/planGates";
import { api, ApiError } from "@/lib/pos/api";
import { consumeAuthNotice } from "@/lib/apiCore";
import { isKitchenRole, KITCHEN_ONLY_KDS_MESSAGE } from "@/lib/roles";
import { featuresScope, primeShopFeatures } from "@/lib/shopFeatures";
import { rememberTenantLocale } from "@/lib/tenantLocale";
import {
  clearSession,
  getSession,
  setBranchId,
  setSession,
  type PosUser,
} from "@/lib/pos/session";
import { useHostAppModuleGate } from "@/lib/useAppModuleGate";
import { useHostShopGate } from "@/lib/useHostShopGate";
import { applyHandoffSession, createHandoffCode, redeemHandoffArrival } from "@/lib/handoff";
import {
  isTenantHost,
  redirectToTenantApp,
  tenantOrigin,
  tenantSlugFromHost,
} from "@/lib/tenantHost";

type LoginData = { token: string; user: PosUser };

export default function LoginPage() {
  const router = useRouter();
  const gate = useHostShopGate();
  const moduleGate = useHostAppModuleGate(APP_MODULE.pos);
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

    if (moduleGate.status === "denied") return;

    // One-time handoff code (#mmcode=): strip from URL, redeem, role-check, then store.
    void redeemHandoffArrival("pos").then((handoff) => {
      if (handoff.status === "ok") {
        // Replaces any stored session for another user (e.g. owner → manager).
        applyHandoffSession(
          handoff.session,
          {
            clear: clearSession,
            set: (slug, token, user) => setSession(slug, token, user as PosUser),
            setBranchId,
          },
          "/pos",
        );
        return;
      }
      if (handoff.status === "error") {
        setError(handoff.message);
        return;
      }
      if (getSession().token) router.replace("/pos");
    });
  }, [router, moduleGate.status]);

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
      if (isKitchenRole(data.user.role)) {
        setError(KITCHEN_ONLY_KDS_MESSAGE);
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
        // The first POS screen draws its tabs from this answer (lib/shopFeatures.ts).
        primeShopFeatures(featuresScope("pos", shop, data.token), shop, me);
        if (!hasPlanFeature(me.features, APP_MODULE.pos)) {
          clearSession();
          setError("Billing / POS is not enabled for this shop.");
          return;
        }
        if (me.current_branch?.id) {
          branchId = me.current_branch.id;
          setBranchId(branchId);
        }
      } catch {
        /* default branch via middleware if header missing */
      }

      if (!isTenantHost() && tenantOrigin(shop)) {
        // Cafe subdomain: hand the session over with a one-time code, never the token.
        const code = await createHandoffCode({
          slug: shop,
          token: data.token,
          surface: "pos",
          branchId,
        }).catch(() => null);
        if (redirectToTenantApp(shop, "/pos/login", code)) return;
      }
      // /pos picks Quick bill or Floor (quick-bill.md § Opening).
      router.replace("/pos");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  if (moduleGate.status === "denied") {
    return (
      <PlanModuleUnavailable product="pos" feature={moduleGate.feature} />
    );
  }

  if (gate.status === "checking" || moduleGate.status === "checking") {
    return (
      <AdminLoginLayout product="pos">
        <div className="admin-login-form">
          <p className="login-intro muted">Checking shop…</p>
        </div>
      </AdminLoginLayout>
    );
  }

  if (gate.status === "missing") {
    return (
      <AdminLoginLayout product="pos">
        <ShopEnquiryForm
          requestedSlug={gate.slug}
          sourcePath="/pos/login"
          variant="admin"
        />
      </AdminLoginLayout>
    );
  }

  if (gate.status === "error") {
    return (
      <AdminLoginLayout product="pos">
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
    <AdminLoginLayout product="pos">
      <form className="admin-login-form" onSubmit={onSubmit} aria-busy={busy}>
        <div className="login-form-icon">
          <AdminIcon name="restaurant" width={24} height={24} />
        </div>
        <span className="login-form-kicker">STAFF POS</span>
        <h2>Welcome back.</h2>
        <p className="login-intro">Sign in to open the floor and take orders.</p>
        {hideShopCode && slug ? (
          <div className="login-shop">
            <AdminIcon name="restaurant" /> {slug}
          </div>
        ) : null}
        {error ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}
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
          <label htmlFor="username">Username</label>
          <input
            id="username"
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="cashier"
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
            <button
              type="button"
              className="password-toggle"
              onClick={() => setShowPassword(!showPassword)}
              aria-label={showPassword ? "Hide password" : "Show password"}
              aria-pressed={showPassword}
            >
              <AdminIcon name="eye" />
            </button>
          </div>
        </div>
        <button className="btn login-submit" type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Open floor"}
          <AdminIcon name="arrow" />
        </button>
      </form>
    </AdminLoginLayout>
  );
}

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { consumeAuthNotice } from "@/lib/apiCore";
import { AdminLoginLayout } from "@/components/admin/AdminLoginLayout";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { getOpsSession, setOpsSession, type OpsUser } from "@/lib/admin/ops-session";

type LoginData = { token: string; user: OpsUser };

export default function OpsLoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  useEffect(() => {
    const notice = consumeAuthNotice();
    if (notice) setError(notice);
    if (getOpsSession().token) router.replace("/superadmin");
  }, [router]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const data = await api<LoginData>("/ops/login/", {
        method: "POST",
        auth: false,
        sessionKind: "ops",
        slug: null,
        body: { username: email.trim(), password },
      });
      setOpsSession(data.token, data.user);
      router.replace("/superadmin");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminLoginLayout operations storyMode="simple">
      <form className="admin-login-form" onSubmit={onSubmit} aria-busy={busy}>
        <div className="login-form-icon"><AdminIcon name="settings" width={24} height={24} /></div>
        <span className="login-form-kicker">SUPERADMIN</span>
        <h2>Welcome back.</h2>
        <p className="login-intro">Sign in to manage shops and MeelMate operations.</p>
        {error ? <div className="error" role="alert">{error}</div> : null}
        <div className="field">
          <label htmlFor="ops-email">Username</label>
          <input
            id="ops-email"
            type="text"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Enter your username"
            autoCapitalize="none"
            spellCheck={false}
            autoComplete="username"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="ops-password">Password</label>
          <div className="password-input">
            <input
              id="ops-password"
              type={showPassword ? "text" : "password"}
              placeholder="Enter your password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
            <button type="button" className="password-toggle" onClick={() => setShowPassword(!showPassword)} aria-label={showPassword ? "Hide password" : "Show password"} aria-pressed={showPassword}><AdminIcon name="eye" /></button>
          </div>
        </div>
        <button className="btn login-submit" type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Sign in to superadmin"}<AdminIcon name="arrow" />
        </button>
        <p className="login-switch">
          Shop owner? <Link href="/admin/login">Admin sign in</Link>
        </p>
      </form>
    </AdminLoginLayout>
  );
}

"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { getOpsSession, setOpsSession, type OpsUser } from "@/lib/admin/ops-session";

type LoginData = { token: string; user: OpsUser };

export default function OpsLoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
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
    <div className="login-stage">
      <form className="panel login-card" onSubmit={onSubmit}>
        <div className="logo-row">
          <Image src={brand.logoSrc} alt={brand.name} width={48} height={48} priority />
          <div>
            <h1>MeelMate ops</h1>
            <p className="muted" style={{ margin: 0 }}>
              Create trial shops · superadmin
            </p>
          </div>
        </div>
        {error ? <div className="error">{error}</div> : null}
        <div className="field">
          <label htmlFor="ops-email">Username</label>
          <input
            id="ops-email"
            type="text"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="meelmate"
            autoComplete="username"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="ops-password">Password</label>
          <input
            id="ops-password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </div>
        <button className="btn btn-primary" type="submit" disabled={busy} style={{ width: "100%" }}>
          {busy ? "Signing in…" : "Open ops"}
        </button>
        <p className="muted" style={{ marginTop: "1rem" }}>
          Shop owner? <Link href="/admin/login">Shop admin login</Link>
        </p>
      </form>
    </div>
  );
}

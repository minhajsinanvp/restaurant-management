"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { getSession, setBranchId, setSession, type PosUser } from "@/lib/pos/session";

type LoginData = { token: string; user: PosUser };

export default function LoginPage() {
  const router = useRouter();
  const [slug, setSlug] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (getSession().token) router.replace("/pos/floor");
  }, [router]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const data = await api<LoginData>("/auth/login/", {
        method: "POST",
        auth: false,
        slug: slug.trim().toLowerCase(),
        body: { username: username.trim(), password },
      });
      setSession(slug.trim().toLowerCase(), data.token, data.user);
      void api<{ current_branch?: { id: string } | null }>("/tenant/me/", {
        slug: slug.trim().toLowerCase(),
        token: data.token,
      })
        .then((me) => {
          if (me.current_branch?.id) setBranchId(me.current_branch.id);
        })
        .catch(() => {
          /* default branch via middleware if header missing */
        });
      router.replace("/pos/floor");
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
            <h1>{brand.name}</h1>
            <p className="muted" style={{ margin: 0 }}>
              Staff POS · floor & tickets
            </p>
          </div>
        </div>
        {error ? <div className="error">{error}</div> : null}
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

"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { getSession, setBranchId, setSession, type AdminUser } from "@/lib/admin/session";

type LoginData = { token: string; user: AdminUser };

export default function LoginPage() {
  const router = useRouter();
  const [slug, setSlug] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (getSession().token) router.replace("/admin");
    const q = new URLSearchParams(window.location.search);
    const qSlug = q.get("slug");
    const qUser = q.get("username") || q.get("email");
    if (qSlug) setSlug(qSlug);
    if (qUser) setUsername(qUser);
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
      // Branch pick is best-effort — never block login if /tenant/me fails
      void api<{ current_branch?: { id: string } | null }>("/tenant/me/", {
        slug: slug.trim().toLowerCase(),
        token: data.token,
      })
        .then((me) => {
          if (me.current_branch?.id) setBranchId(me.current_branch.id);
        })
        .catch(() => {
          /* middleware picks default branch without header */
        });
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
            </p>
          </div>
        </div>
        {error ? <div className="error">{error}</div> : null}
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
        <p className="muted" style={{ marginTop: "1rem" }}>
          MeelMate staff? <Link href="/superadmin/login">Superadmin</Link>
        </p>
      </form>
    </div>
  );
}

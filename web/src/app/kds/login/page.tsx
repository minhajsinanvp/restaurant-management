"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/kds/api";
import { brand } from "@/lib/kds/brand";
import { getSession, setSession, type KdsUser } from "@/lib/kds/session";

type LoginData = { token: string; user: KdsUser };

export default function LoginPage() {
  const router = useRouter();
  const [slug, setSlug] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (getSession().token) router.replace("/kds/board");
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
      router.replace("/kds/board");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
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

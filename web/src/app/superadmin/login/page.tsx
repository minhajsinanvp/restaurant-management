"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { BrandMark } from "@/components/BrandMark";
import { PasswordInput } from "@/components/PasswordInput";
import { superadminLogin } from "@/lib/superadmin-api";
import "@/styles/admin-pos.css";
import "@/styles/login-theme.css";

export default function SuperAdminLoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setLoading(true);
    setError("");
    const fd = new FormData(e.currentTarget);
    try {
      await superadminLogin(String(fd.get("username") || ""), String(fd.get("password") || ""));
      router.push("/superadmin");
    } catch {
      setError("Invalid superadmin credentials");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-page">
      <form className="login-card" onSubmit={onSubmit}>
        <BrandMark className="login-brand" size={56} priority />
        <p className="lede">Superadmin — manage platform accounts</p>
        <div className="field">
          <label htmlFor="username">Username</label>
          <input id="username" name="username" type="text" required autoComplete="username" placeholder="superadmin" />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <PasswordInput id="password" name="password" required autoComplete="current-password" placeholder="Your password" />
        </div>
        {error ? <p style={{ color: "var(--bad)", margin: 0, fontSize: 13 }}>{error}</p> : null}
        <button className="btn btn-primary" type="submit" disabled={loading}>
          {loading ? "Signing in…" : "Log in"}
        </button>
      </form>
    </div>
  );
}

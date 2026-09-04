"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { BrandMark } from "@/components/BrandMark";
import { PasswordInput } from "@/components/PasswordInput";
import { login } from "@/lib/api";
import "@/styles/login-theme.css";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setLoading(true);
    setError("");
    const fd = new FormData(e.currentTarget);
    try {
      await login(String(fd.get("username") || ""), String(fd.get("password") || ""));
      router.push("/admin");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid username or password");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-page login-page--venue">
      <form className="login-card" onSubmit={onSubmit}>
        <BrandMark className="login-brand" size={56} priority />
        <p className="lede">Sign in to manage your restaurant or cafe</p>
        <p className="lede" style={{ marginTop: 0, fontSize: 13 }}>
          Server staff: use the{" "}
          <a href="/serve/login">server board login</a>
        </p>
        <div className="field">
          <label htmlFor="username">Username</label>
          <input id="username" name="username" type="text" autoComplete="username" placeholder="Your username" required />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <PasswordInput id="password" name="password" autoComplete="current-password" placeholder="Your password" required />
        </div>
        {error ? <p className="login-error">{error}</p> : null}
        <button className="btn btn-primary" type="submit" disabled={loading}>
          {loading ? "Signing in…" : "Log in"}
        </button>
      </form>
    </div>
  );
}

"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { BrandMark } from "@/components/BrandMark";
import { PasswordInput } from "@/components/PasswordInput";
import { staffLogin } from "@/lib/api";
import "@/styles/login-theme.css";

export default function ServeLoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setLoading(true);
    setError("");
    const fd = new FormData(e.currentTarget);
    try {
      const data = await staffLogin(
        String(fd.get("username") || ""),
        String(fd.get("pin") || ""),
      );
      const duty = (data.user?.duty || "").toUpperCase();
      if (duty !== "SERVER") {
        const { clearTokens } = await import("@/lib/api");
        clearTokens();
        setError("This login is for server staff only (duty = Server).");
        return;
      }
      router.push("/serve");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid username or PIN");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-page login-page--venue">
      <form className="login-card" onSubmit={onSubmit}>
        <BrandMark className="login-brand" size={56} priority />
        <p className="lede">Server board — mark Served / Unserved</p>
        <div className="field">
          <label htmlFor="username">Staff username</label>
          <div className="login-input-with-icon">
            <span className="material-symbols-outlined login-field-icon" aria-hidden>
              badge
            </span>
            <input
              id="username"
              name="username"
              type="text"
              autoComplete="username"
              placeholder="Staff username"
              required
            />
          </div>
        </div>
        <div className="field">
          <label htmlFor="pin">Access PIN</label>
          <div className="login-input-with-icon">
            <span className="material-symbols-outlined login-field-icon" aria-hidden>
              lock
            </span>
            <PasswordInput
              id="pin"
              name="pin"
              autoComplete="current-password"
              placeholder="4-digit PIN"
              maxLength={4}
              inputMode="numeric"
              required
            />
          </div>
        </div>
        {error ? <p className="login-error">{error}</p> : null}
        <button className="btn btn-primary" type="submit" disabled={loading}>
          {loading ? "Signing in…" : "Open serve board"}
          <span className="material-symbols-outlined" aria-hidden>
            arrow_forward
          </span>
        </button>
        <p className="lede" style={{ marginTop: 16, marginBottom: 0, fontSize: 13 }}>
          Shop managers: <a href="/login">Admin login</a>
        </p>
      </form>
    </div>
  );
}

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
        String(fd.get("tenant") || "bigdaycafe"),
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
          <label htmlFor="tenant">Restaurant code</label>
          <input
            id="tenant"
            name="tenant"
            type="text"
            defaultValue="bigdaycafe"
            autoCapitalize="none"
            autoComplete="organization"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="username">Username</label>
          <input
            id="username"
            name="username"
            type="text"
            autoComplete="username"
            placeholder="meera"
            defaultValue="meera"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="pin">PIN</label>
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
        {error ? <p className="login-error">{error}</p> : null}
        <button className="btn btn-primary" type="submit" disabled={loading}>
          {loading ? "Signing in…" : "Open serve board"}
        </button>
        <p className="lede" style={{ marginTop: 16, marginBottom: 0, fontSize: 13 }}>
          Demo: meera / 1234 · Manager admin uses{" "}
          <a href="/login">/login</a>
        </p>
      </form>
    </div>
  );
}

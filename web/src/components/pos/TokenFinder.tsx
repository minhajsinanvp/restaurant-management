"use client";

import { type FormEvent, useId, useState } from "react";

import { ApiError } from "@/lib/pos/api";
import {
  findTokenTicket,
  noTokenTicketMessage,
  parseTokenQuery,
  TOKEN_QUERY_HINT,
  type TokenFields,
} from "@/lib/pos/tokens";
import { isOnline } from "@/lib/ui/useOnline";

export type TokenTicket = TokenFields & { id: string; status: string };

function isNetworkError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.code === "network_error");
}

/**
 * "Find token" above the floor's takeaway strip (takeaway-tokens.md § POS UI): type the
 * number a guest holds, Enter / Open → that open ticket. Looks in the strip first (instant,
 * works offline); on a miss and online, asks the server once (`lookup`, `GET /orders/?token=N`)
 * in case the strip is a poll behind. Otherwise says "No open ticket with token 23".
 */
export function TokenFinder({
  orders,
  onOpen,
  lookup,
}: {
  /** The strip's open takeaway tickets (newest first). */
  orders: ReadonlyArray<TokenTicket>;
  onOpen: (orderId: string) => void;
  /** Server lookup for a token the strip doesn't have yet. */
  lookup?: (token: number) => Promise<ReadonlyArray<TokenTicket>>;
}) {
  const inputId = useId();
  const msgId = useId();
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  /** `invalid` = not a token number (marks the input); `error` = lookup refused; `info` = no match. */
  const [message, setMessage] = useState<{ text: string; kind: "invalid" | "error" | "info" } | null>(null);

  function open(orderId: string) {
    setMessage(null);
    setQuery("");
    onOpen(orderId);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const token = parseTokenQuery(query);
    if (token === null) {
      setMessage({ text: TOKEN_QUERY_HINT, kind: "invalid" });
      return;
    }
    const local = findTokenTicket(orders, token);
    if (local) {
      open(local.id);
      return;
    }
    if (lookup && isOnline()) {
      setBusy(true);
      try {
        const rows = await lookup(token);
        const found = findTokenTicket(Array.isArray(rows) ? rows : [], token);
        if (found) {
          open(found.id);
          return;
        }
      } catch (err) {
        // A real refusal (403, 5xx…) is shown with its Ref; a dropped connection falls
        // through to the strip's answer.
        if (!isNetworkError(err)) {
          setMessage({
            text: err instanceof ApiError ? err.message : "Could not look up the token",
            kind: "error",
          });
          return;
        }
      } finally {
        setBusy(false);
      }
    }
    setMessage({ text: noTokenTicketMessage(token), kind: "info" });
  }

  return (
    <form className="token-finder" onSubmit={(e) => void onSubmit(e)} noValidate>
      <div className="field">
        <label htmlFor={inputId}>Find token</label>
        <input
          id={inputId}
          type="text"
          inputMode="numeric"
          pattern="[0-9]*"
          enterKeyHint="go"
          maxLength={6}
          autoComplete="off"
          placeholder="e.g. 23"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setMessage(null);
          }}
          aria-describedby={message ? msgId : undefined}
          aria-invalid={message?.kind === "invalid" ? true : undefined}
        />
      </div>
      <button type="submit" className="btn btn-ghost" disabled={busy}>
        {busy ? "Finding…" : "Open"}
      </button>
      <p id={msgId} className={`token-finder__msg${message && message.kind !== "info" ? " is-error" : ""}`} role="status">
        {message?.text ?? ""}
      </p>
    </form>
  );
}

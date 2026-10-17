/**
 * Daily takeaway token numbers — pure helpers (contract: docs/v2/types/takeaway-tokens.md).
 * No React, no network: the POS ticket badge, floor strip + "Find token", KDS card title,
 * receipt block and the admin "Counter tokens" panel build on these;
 * tests/unit/tokens.test.ts covers them.
 *
 * The server's `token_label` is the show-or-hide switch: it is "" for dine-in, when the shop
 * has tokens off, and once an order moves onto a table (the order keeps `token_number` for
 * history, but nothing shows it any more). Numbers are rendered from `token_number` so the
 * compact forms ("#23", "TOKEN 23") stay consistent.
 */

import { isOrderActive } from "@/lib/orderStatus";

/** Token fields on an order / KDS ticket / receipt. `table` only exists on POS orders. */
export type TokenFields = {
  table?: string | null;
  token_number?: number | null;
  token_label?: string | null;
};

/** Shown instead of a number while a takeaway is still queued offline (assigned on sync). */
export const TOKEN_ON_SYNC = "Token on sync";

/** `token_max` rules (shop setting): 0 = never restart, else 9..9999; default 999. */
export const TOKEN_MAX_DEFAULT = 999;
export const TOKEN_MAX_MIN = 9;
export const TOKEN_MAX_LIMIT = 9999;

/**
 * The token number to show, or null: needs a non-empty `token_label` and a positive whole
 * `token_number`, and never on an order with a table (dine-in / moved). Missing fields (an
 * older API) → null.
 */
export function shownToken(order: TokenFields | null | undefined): number | null {
  if (!order || order.table) return null;
  const label = typeof order.token_label === "string" ? order.token_label.trim() : "";
  if (!label) return null;
  const n = order.token_number;
  return typeof n === "number" && Number.isInteger(n) && n > 0 ? n : null;
}

/**
 * Ticket badge text: "Token 23"; {@link TOKEN_ON_SYNC} for a takeaway still queued offline
 * (the server assigns the number when it creates the order) unless the shop has tokens off;
 * "" when nothing should show.
 */
export function tokenBadgeText(
  order: TokenFields | null | undefined,
  opts: { pending?: boolean; tokensEnabled?: boolean } = {},
): string {
  if (opts.pending) return opts.tokensEnabled === false ? "" : TOKEN_ON_SYNC;
  const n = shownToken(order);
  return n === null ? "" : `Token ${n}`;
}

/** Floor takeaway tile lead, split so the token can be the big part: `{ token: "#23", order }`. */
export function tokenTileParts(order: TokenFields & { number: string }): { token: string | null; order: string } {
  const n = shownToken(order);
  return { token: n === null ? null : `#${n}`, order: order.number };
}

/** Floor takeaway tile lead: "#23 · ORD-0091"; just the order number when no token shows. */
export function tokenTileText(order: TokenFields & { number: string }): string {
  const parts = tokenTileParts(order);
  return parts.token ? `${parts.token} · ${parts.order}` : parts.order;
}

/**
 * `tokens_enabled` from `GET /tenant/settings/`, for the floor's queued-offline tiles.
 * `null` = not loaded (offline since the page opened) → the server default (on);
 * loaded without the field (older API, no tokens) → off.
 */
export function shopUsesTokens(settings: { tokens_enabled?: unknown } | null): boolean {
  if (settings === null) return true;
  return typeof settings.tokens_enabled === "boolean" ? settings.tokens_enabled : false;
}

/* ---- Floor: "Find token" ---- */

/**
 * A typed token → number, or null. Accepts "23", " 23 ", "#23" and "Token 23"; leading zeros
 * are fine ("007" → 7). Anything else (letters, decimals, 0, above 9999) → null.
 */
export function parseTokenQuery(raw: string): number | null {
  const value = raw.trim().replace(/^token\s*/i, "").replace(/^#\s*/, "");
  if (!/^\d{1,5}$/.test(value)) return null;
  const n = Number(value);
  return n > 0 && n <= TOKEN_MAX_LIMIT ? n : null;
}

/**
 * The open takeaway ticket showing this token, or null. First match wins: order lists come
 * newest first (`-created_at`), so after a same-day wrap the newer ticket is picked.
 */
export function findTokenTicket<T extends TokenFields & { status: string }>(
  orders: ReadonlyArray<T>,
  token: number | string,
): T | null {
  const n = typeof token === "number" ? token : parseTokenQuery(token);
  if (n === null) return null;
  return orders.find((o) => isOrderActive(o.status) && shownToken(o) === n) ?? null;
}

/** Message when no open ticket has the token. */
export function noTokenTicketMessage(token: number): string {
  return `No open ticket with token ${token}`;
}

/** Message when the typed text is not a token number. */
export const TOKEN_QUERY_HINT = "Type a token number, e.g. 23";

/* ---- Admin: "Restart after" (token_max) ---- */

/** Problem with the typed "Restart after" value, or null. 0 = never; else 9 to 9999. */
export function tokenMaxError(raw: string): string | null {
  const value = raw.trim();
  if (!/^\d+$/.test(value)) return "Enter a whole number: 0 (never restart) or 9 to 9999.";
  const n = Number(value);
  if (n === 0) return null;
  if (n < TOKEN_MAX_MIN) return `Use at least ${TOKEN_MAX_MIN}, or 0 to never restart.`;
  if (n > TOKEN_MAX_LIMIT) return `Use ${TOKEN_MAX_LIMIT} or less, or 0 to never restart.`;
  return null;
}

/** API value for `token_max`. Call after {@link tokenMaxError} returned null. */
export function tokenMaxValue(raw: string): number {
  return Number(raw.trim());
}

/** Form value for the saved setting (missing → the default 999). */
export function tokenMaxInput(settings: { token_max?: number | null } | null | undefined): string {
  const n = settings?.token_max;
  return String(typeof n === "number" && Number.isInteger(n) && n >= 0 ? n : TOKEN_MAX_DEFAULT);
}

/** Staff note under the panel after a save. */
export function tokenSettingsMessage(saved: { tokens_enabled?: boolean; token_max?: number }): string {
  if (saved.tokens_enabled === false) return "Off — new takeaway orders get no token. Existing tokens stay.";
  const max = saved.token_max ?? TOKEN_MAX_DEFAULT;
  return max === 0
    ? "On — tokens count up all day and restart at 1 each business day."
    : `On — tokens go 1 to ${max}, then start at 1 again (and each business day).`;
}

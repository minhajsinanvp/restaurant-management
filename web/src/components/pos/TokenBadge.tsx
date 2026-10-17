import { tokenBadgeText, type TokenFields } from "@/lib/pos/tokens";

/**
 * Large "Token 23" badge beside the order number on a takeaway ticket (takeaway-tokens.md §
 * POS UI). "Token on sync" while the takeaway is still queued offline (`pending`). Renders
 * nothing for dine-in, when the shop has tokens off, or once the order moved onto a table.
 * Not interactive: plain text, so screen readers read it with the heading it sits next to.
 */
export function TokenBadge({
  order,
  pending = false,
  tokensEnabled,
}: {
  order: TokenFields | null | undefined;
  /** The order is still in the offline outbox; the server assigns the number on sync. */
  pending?: boolean;
  /** Shop setting, only consulted for `pending` (the server's label decides otherwise). */
  tokensEnabled?: boolean;
}) {
  const text = tokenBadgeText(order, { pending, tokensEnabled });
  if (!text) return null;
  return <span className={`token-badge${pending ? " is-pending" : ""}`}>{text}</span>;
}

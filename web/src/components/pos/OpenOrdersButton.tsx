import Link from "next/link";

import { openOrdersHref, type OpenOrdersFrom } from "@/lib/pos/openTickets";

/**
 * Top-bar button **Open orders N** (Quick bill and Floor; quick-bill.md § Open orders screen):
 * a link to `/pos/open`, Unpaid's look in gold. Hidden when nothing is open; an order open
 * 30 min or more is late (red, "· N late"). `from` makes the screen's Back return here.
 */
export function OpenOrdersButton({ count, late, from }: { count: number; late: number; from: OpenOrdersFrom }) {
  if (count <= 0) return null;
  return (
    <Link
      className={`btn btn-ghost open-orders-btn${late ? " has-late" : ""}`}
      href={openOrdersHref(from)}
      aria-label={`Open orders: ${count}${late ? `, ${late} late` : ""}`}
    >
      Open orders <span className="unpaid-strip__count open-orders-btn__count">{count}</span>
      {late ? <span className="unpaid-menu__late">· {late} late</span> : null}
    </Link>
  );
}

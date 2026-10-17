"use client";

import Image from "next/image";
import Link from "next/link";

import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { mergedIntoId } from "@/lib/orderStatus";
import { brand } from "@/lib/pos/brand";
import { orderPlaceLabel } from "@/lib/pos/tableMoves";
import type { Order } from "@/lib/pos/types";

/**
 * Ticket screen for an order that was merged into another one (table-moves.md § POS UI):
 * a stale tab, or a ticket emptied by Move items on another device. Read-only — no menu,
 * no bill actions — with a link to the ticket that now holds the items.
 */
export function MergedTicketView({ order, slug }: { order: Order; slug: string }) {
  const targetId = mergedIntoId(order);
  const targetNumber = order.merged_into_number || null;
  const place = orderPlaceLabel(order);

  return (
    <div className="app-shell">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>
              {order.number} · {slug}
            </span>
          </div>
        </div>
        <div className="topbar-actions topbar-actions--ticket">
          <Link className="btn btn-ghost" href="/pos/floor">
            Back to floor
          </Link>
        </div>
      </header>
      <main className="main">
        <section className="panel merged-notice" aria-labelledby="merged-notice-title">
          <h1 id="merged-notice-title">Merged into {targetNumber || "another ticket"}</h1>
          <p className="muted" role="status">
            {order.number} ({place}) was merged. Its items are on {targetNumber || "that ticket"} now — open it
            to keep ordering or to bill.
          </p>
          {targetId ? (
            <Link className="btn btn-primary" href={`/pos/ticket/${targetId}`}>
              Open {targetNumber || "that ticket"}
            </Link>
          ) : (
            <Link className="btn btn-ghost" href="/pos/floor">
              Find it on the floor
            </Link>
          )}
        </section>
      </main>
    </div>
  );
}

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ApiError } from "@/lib/pos/api";
import { stripAmounts, stripPrinted, stripTables, stripTakeaways, type StripTable } from "@/lib/pos/billStrip";
import { refreshLiveFloor, useLiveFloor } from "@/lib/pos/liveFloor";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import { getPendingTable } from "@/lib/pos/offline/pendingTables";
import { usePosFrame } from "@/lib/pos/posFrame";
import { roleCanBill } from "@/lib/pos/quickBill";
import type { Order } from "@/lib/pos/types";
import { usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";

/**
 * The billing screen's **bill strip** (quick-bill.md § Bill strip): Counter, + Takeaway, the
 * open takeaways and every table in one row above the menu. A tap switches the bill on the
 * right — Counter is Quick bill, a takeaway or a busy table opens its ticket, a free table
 * starts an order on it — while the menu stays where it is. **All tables** opens the Floor
 * (bookings, Mine / All, joined tables).
 *
 * Hidden for a shop with no tables and no open takeaway (Counter alone has nothing to switch).
 */
export function BillStrip({
  active,
  onTakeaway,
  onError,
  onNote,
}: {
  /** The bill on the right now: "counter" (Quick bill) or the ticket's order id. */
  active: "counter" | string;
  /** Quick bill: switch its own cart to Takeaway. Elsewhere the strip opens Quick bill in Takeaway. */
  onTakeaway?: () => void;
  onError: (message: string) => void;
  onNote?: (message: string) => void;
}) {
  const router = useRouter();
  const session = usePosSession();
  const frame = usePosFrame();
  const signedIn = session.ready && !!session.token;
  // Table chips and All tables only with Tables on (`/tables/floor/` is not asked otherwise).
  const tables = usePosFeatures().has("tables.floor");
  const live = useLiveFloor({ enabled: signedIn, tables });
  const canBill = roleCanBill(session.user?.role, frame?.waitersCanBill ?? true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const rowRef = useRef<HTMLDivElement>(null);

  const now = live?.at ?? 0;
  const amounts = stripAmounts(live?.totals);
  const printed = stripPrinted(live?.totals);
  const takeaways = live ? stripTakeaways(live.orders, now, amounts, printed, active) : [];
  const tableChips =
    live?.floor && tables ? stripTables(live.floor, live.orders, now, amounts, printed, active) : [];

  // Keep the chip of the bill on the right in view (sideways only: never scroll the page).
  useEffect(() => {
    const row = rowRef.current;
    const chip = row?.querySelector<HTMLElement>('[aria-current="true"]');
    if (!row || !chip) return;
    const left = chip.offsetLeft - row.offsetLeft;
    if (left < row.scrollLeft || left + chip.offsetWidth > row.scrollLeft + row.clientWidth) {
      row.scrollLeft = Math.max(0, left - 16);
    }
  }, [active, takeaways.length, tableChips.length]);

  if (!signedIn || (!tables && takeaways.length === 0)) return null;

  async function openTable(chip: StripTable) {
    if (busyId) return;
    if (chip.kind === "blocked") return;
    if (chip.orderId) {
      if (chip.orderId === active) return;
      if (typeof navigator !== "undefined" && !navigator.onLine) {
        onError("Reconnect to open an existing ticket");
        return;
      }
      router.push(`/pos/ticket/${chip.orderId}`);
      return;
    }
    if (chip.kind === "reserved") {
      // Bookings (hold time, Seated) live on the Floor.
      router.push("/pos/floor");
      return;
    }
    if (chip.kind !== "free") return;
    setBusyId(chip.id);
    try {
      if (await getPendingTable(chip.id)) {
        onNote?.(`Table ${chip.code} is already queued offline. Its ticket opens when synced.`);
        return;
      }
      const result = await mutateOrQueue<Order>({
        path: "/orders/",
        method: "POST",
        body: { table_id: chip.id },
        kind: "order.create",
        table_id: chip.id,
        open_after_sync: true,
      });
      if ("queued" in result && result.queued) {
        onNote?.(
          result.alreadyQueued
            ? `Table ${chip.code} already queued — opens the ticket when synced.`
            : `Offline — ${chip.code} held. Its ticket opens when synced.`,
        );
        return;
      }
      void refreshLiveFloor(true);
      router.push(`/pos/ticket/${result.data.id}`);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : `Could not open ${chip.code}`);
    } finally {
      setBusyId(null);
    }
  }

  async function newTakeaway() {
    if (onTakeaway) {
      onTakeaway();
      return;
    }
    // Billing roles take takeaways on Quick bill, Takeaway already on (quick-bill.md "Cart").
    if (canBill) {
      router.push("/pos/counter?takeaway=1");
      return;
    }
    if (busyId) return;
    setBusyId("takeaway");
    try {
      const result = await mutateOrQueue<Order>({
        path: "/orders/",
        method: "POST",
        body: { table_label: "Takeaway" },
        kind: "order.create",
        open_after_sync: true,
      });
      if ("queued" in result && result.queued) {
        onNote?.(result.alreadyQueued ? "Takeaway already queued — opens when synced." : "Offline — takeaway queued.");
        return;
      }
      void refreshLiveFloor(true);
      router.push(`/pos/ticket/${result.data.id}`);
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "Could not start takeaway");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="bill-strip" role="group" aria-label="Bill for">
      <div className="bill-strip__row" ref={rowRef}>
        {canBill ? (
          <Link
            href="/pos/counter"
            className={`bill-chip bill-chip--counter${active === "counter" ? " is-active" : ""}`}
            aria-current={active === "counter" ? "true" : undefined}
          >
            <span className="bill-chip__code">Counter</span>
            <span className="bill-chip__sub">Quick bill</span>
          </Link>
        ) : null}
        <button
          type="button"
          className="bill-chip bill-chip--new"
          data-leaves
          disabled={busyId === "takeaway"}
          onClick={() => void newTakeaway()}
        >
          <span className="bill-chip__code">+ Takeaway</span>
          <span className="bill-chip__sub">{busyId === "takeaway" ? "Opening…" : "New"}</span>
        </button>
        {takeaways.map((t) => {
          const isActive = t.orderId === active;
          return (
            <button
              key={t.orderId}
              type="button"
              className={`bill-chip${t.late ? " is-late" : ""}${t.printed ? " is-printed" : ""}${isActive ? " is-active" : ""}`}
              data-kind="busy"
              data-leaves
              aria-current={isActive ? "true" : undefined}
              aria-label={t.label}
              onClick={() => (isActive ? undefined : router.push(`/pos/ticket/${t.orderId}`))}
            >
              <span className="bill-chip__top">
                <span className="bill-chip__code">{t.code}</span>
                {t.printed ? (
                  <span className="bill-chip__printed">Printed</span>
                ) : t.age ? (
                  <span className="bill-chip__age">{t.age}</span>
                ) : null}
              </span>
              <span className="bill-chip__sub">{t.sub}</span>
            </button>
          );
        })}
        {tableChips.length ? <span className="bill-strip__rule" aria-hidden="true" /> : null}
        {tableChips.map((t) => {
          const isActive = !!t.orderId && t.orderId === active;
          return (
            <button
              key={t.id}
              type="button"
              className={`bill-chip${t.late ? " is-late" : ""}${t.printed ? " is-printed" : ""}${isActive ? " is-active" : ""}`}
              data-kind={t.kind}
              data-leaves
              aria-current={isActive ? "true" : undefined}
              aria-label={t.label}
              aria-busy={busyId === t.id || undefined}
              disabled={t.kind === "blocked" || busyId === t.id}
              onClick={() => void openTable(t)}
            >
              <span className="bill-chip__top">
                <span className="bill-chip__code">{t.code}</span>
                {t.printed ? (
                  <span className="bill-chip__printed">Printed</span>
                ) : t.late ? (
                  <span className="bill-chip__late">Late</span>
                ) : t.age ? (
                  <span className="bill-chip__age">{t.age}</span>
                ) : null}
              </span>
              <span className="bill-chip__sub">{busyId === t.id ? "Opening…" : t.sub}</span>
            </button>
          );
        })}
      </div>
      {tables ? (
        <Link href="/pos/floor" className="bill-strip__all">
          {/* Dining table with a chair each side: the same picture as Admin → Tables (AdminIcon "table"). */}
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M4 5v14 M4 14h4v5 M20 5v14 M20 14h-4v5 M7.5 10h9 M12 10v9 M9.5 19h5" />
          </svg>
          All tables
        </Link>
      ) : null}
    </div>
  );
}

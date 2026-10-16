"use client";

import Image from "next/image";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PosThumb } from "@/components/pos/PosThumb";
import { BillSummary } from "@/components/pos/BillSummary";
import { BuyerDetailsButton } from "@/components/pos/BuyerDetailsSheet";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { formatCurrency } from "@/lib/money";
import { displayBillNumber, isProvisionalNumber } from "@/lib/receipt";
import {
  CANCEL_REASONS,
  DISCOUNT_REASONS,
  ReasonSheet,
  VOID_REASONS,
} from "@/components/pos/ReasonSheet";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { categorySampleUrl, resolveMediaUrl } from "@/lib/pos/mediaUrl";
import { loadCache, saveCache } from "@/lib/pos/offline/cache";
import {
  INVOICE_RESOLVED_EVENT,
  type InvoiceResolved,
} from "@/lib/pos/offline/invoiceResolved";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import { newClientUuid } from "@/lib/pos/offline/outbox";
import {
  invoiceLockedMessage,
  isInvoiceLocked,
  paymentAttemptKey,
  settlePaymentAttempt,
} from "@/lib/pos/payments";
import { usePosSession } from "@/lib/pos/usePosSession";
import type {
  CatalogCategory,
  Invoice,
  MenuItem,
  Order,
} from "@/lib/pos/types";

type PayMethod = "cash" | "upi" | "card";
type MenuVariant = MenuItem["variants"][number];

function lineHasInvoice(line: { invoice?: string | null }): boolean {
  return Boolean(line.invoice);
}

const ORDER_STATUS_LABEL: Record<string, string> = {
  open: "Open",
  in_kitchen: "In kitchen",
  ready: "Ready",
  served: "Served",
  billed: "Billed",
  closed: "Closed",
  cancelled: "Cancelled",
};

export default function TicketPage() {
  const params = useParams<{ orderId: string }>();
  const router = useRouter();
  const orderId = params.orderId;

  const [order, setOrder] = useState<Order | null>(null);
  const [menu, setMenu] = useState<MenuItem[]>([]);
  const [categories, setCategories] = useState<CatalogCategory[]>([]);
  const [menuCategory, setMenuCategory] = useState<string>("all");
  const [menuQuery, setMenuQuery] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [payMethod, setPayMethod] = useState<PayMethod>("cash");
  const [upiRef, setUpiRef] = useState("");
  const [payAmount, setPayAmount] = useState("");
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [seatPick, setSeatPick] = useState("");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [pickItem, setPickItem] = useState<MenuItem | null>(null);
  /** Per-variant qty when item has 2+ sizes; single key `_` for plain/one-size. */
  const [pickQtys, setPickQtys] = useState<Record<string, number>>({});
  const [voidTarget, setVoidTarget] = useState<{ id: string; name: string } | null>(
    null,
  );
  const [voidReason, setVoidReason] = useState("");
  const [cancelSheetOpen, setCancelSheetOpen] = useState(false);
  /** Lowering qty on a line already sent to the kitchen = partial void (reason + PIN). */
  const [qtyCut, setQtyCut] = useState<
    { id: string; name: string; from: number; to: number } | null
  >(null);
  /** In-app confirm for leaving with an open bill (replaces window.confirm). */
  const [leavePrompt, setLeavePrompt] = useState<null | "paid" | "discard">(null);
  const [discType, setDiscType] = useState<"none" | "percent" | "fixed">("none");
  const [discValue, setDiscValue] = useState("");
  const [discReason, setDiscReason] = useState("");
  const [scType, setScType] = useState<"none" | "percent" | "fixed">("none");
  const [scValue, setScValue] = useState("");
  const [waitersCanBill, setWaitersCanBill] = useState(true);
  const session = usePosSession();

  function syncPricingForm(inv: Invoice) {
    const dt = (inv.discount_type as "none" | "percent" | "fixed") || "none";
    const st =
      (inv.service_charge_type as "none" | "percent" | "fixed") || "none";
    setDiscType(dt);
    setDiscValue(
      dt === "none" ? "" : String(inv.discount_value ?? "").replace(/\.00$/, ""),
    );
    setDiscReason(inv.discount_reason || "");
    setScType(st);
    setScValue(
      st === "none"
        ? ""
        : String(inv.service_charge_value ?? "").replace(/\.00$/, ""),
    );
  }

  const load = useCallback(async () => {
    if (!orderId) return;
    try {
      const [o, items, cats, me] = await Promise.all([
        api<Order>(`/orders/${orderId}/`),
        api<MenuItem[]>("/catalog/items/"),
        api<CatalogCategory[]>("/catalog/categories/").catch(
          () => [] as CatalogCategory[],
        ),
        api<{ waiters_can_bill?: boolean }>("/tenant/me/").catch(() => ({
          waiters_can_bill: true,
        })),
      ]);
      setWaitersCanBill(me.waiters_can_bill !== false);
      setOrder(o);
      setMenu(items.filter((i) => i));
      setCategories(
        [...cats].sort(
          (a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0),
        ),
      );
      const unbilled = o.lines.filter(
        (l) => l.status !== "void" && !lineHasInvoice(l),
      );
      // Do not auto-check all lines — staff picks seat/items on purpose
      setSelectedIds(new Set());
      if (o.invoice) {
        const inv = await api<Invoice>(`/billing/invoices/${o.invoice}/`);
        if (inv.status === "open") {
          setInvoice(inv);
          setPayAmount(inv.amount_due ?? inv.total);
          syncPricingForm(inv);
          setNote(
            unbilled.length > 0
              ? `Open bill — pay & close, then bill remaining ${unbilled.length} item(s)`
              : "Open bill — pay & close to finish",
          );
        } else if (unbilled.length === 0) {
          setInvoice(inv);
          setPayAmount("0.00");
        } else {
          setInvoice(null);
          setPayAmount("");
          setSelectedIds(new Set(unbilled.map((l) => l.id)));
          setNote(
            `${unbilled.length} item(s) still unbilled — select seat/items and bill`,
          );
        }
      } else {
        setInvoice(null);
        setPayAmount("");
      }
      const cached = await loadCache();
      await saveCache(items, cached?.floor || []);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      const cached = await loadCache();
      if (cached?.menu_items?.length) {
        setMenu(cached.menu_items);
        setError("Offline — menu from cache; ticket needs reconnect to refresh");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [orderId, router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/pos/login");
      return;
    }
    if (!orderId) {
      router.replace("/pos/floor");
      return;
    }
    void load();
  }, [load, orderId, router, session.ready, session.token]);

  useEffect(() => {
    function onResolved(ev: Event) {
      const detail = (ev as CustomEvent<InvoiceResolved>).detail;
      if (!detail) return;
      if (detail.orderId && detail.orderId !== orderId) return;
      setInvoice((prev) => {
        if (!prev || prev.id !== detail.provisionalId) return prev;
        return { ...prev, id: detail.invoiceId, number: prev.number === "OFFLINE" ? "…" : prev.number };
      });
      void refreshInvoice(detail.invoiceId)
        .then((inv) => {
          setNote(`Bill synced — ${displayBillNumber(inv.number)}`);
        })
        .catch(() => {
          /* still offline after path rewrite */
        });
      void load();
    }
    window.addEventListener(INVOICE_RESOLVED_EVENT, onResolved);
    return () => window.removeEventListener(INVOICE_RESOLVED_EVENT, onResolved);
  }, [load, orderId]);

  // Tenant currency (never a hardcoded symbol): bill first, then the menu.
  const currency = invoice?.currency_code || menu[0]?.currency_code || "INR";
  const money = useCallback((v: string | number | null | undefined) => formatCurrency(v, currency), [currency]);

  const lineTotal = useMemo(() => {
    if (!order) return "0.00";
    return order.lines
      .filter((line) => line.status !== "void")
      .reduce((sum, line) => sum + Number(line.quantity) * Number(line.unit_price), 0)
      .toFixed(2);
  }, [order]);

  const pendingCount = useMemo(
    () => order?.lines.filter((l) => l.status === "pending").length ?? 0,
    [order],
  );

  // Partial bills OK; ticket done only when order fully billed + last invoice closed (or cancelled).
  const cancelled = order?.status === "cancelled";
  const fullyBilled = order?.status === "billed";
  const invoiceOpen = invoice?.status === "open";
  const invoiceClosed = invoice?.status === "closed";
  const unbilledLines = useMemo(
    () => (order?.lines || []).filter((l) => l.status !== "void" && !lineHasInvoice(l)),
    [order],
  );
  const ticketDone =
    cancelled || (fullyBilled && (!invoice || invoiceClosed));
  const canSendKitchen =
    !!order && !cancelled && !fullyBilled && pendingCount > 0;
  const canAdd = !!order && !cancelled && !fullyBilled;
  // New bill only when no open invoice (finish pay first)
  const roleCanBill =
    session.user?.role !== "waiter" || waitersCanBill;
  const canBillSelection =
    !!order &&
    !cancelled &&
    !invoiceOpen &&
    unbilledLines.length > 0 &&
    selectedIds.size > 0 &&
    roleCanBill;
  const canBillAll =
    !!order &&
    !cancelled &&
    !invoiceOpen &&
    unbilledLines.length > 0 &&
    roleCanBill;
  const canPay = !!invoice && invoiceOpen && !cancelled && roleCanBill;
  const canCancel =
    !!order &&
    !cancelled &&
    !fullyBilled &&
    !(order.lines || []).some((l) => lineHasInvoice(l));
  const isTakeaway = !!order && !order.table;
  const seatLabel = order?.table_label || (isTakeaway ? "Takeaway" : "Ticket");
  const seatOptions = useMemo(() => {
    const capacity = Math.max(0, Math.min(Number(order?.table_capacity) || 0, 26));
    const letters = Array.from({ length: capacity }, (_, i) =>
      String.fromCharCode(65 + i),
    );
    // Keep seats already used on lines if capacity was lowered later.
    for (const line of order?.lines ?? []) {
      const s = (line.seat || "").trim();
      if (s && !letters.includes(s)) letters.push(s);
    }
    return ["", ...letters];
  }, [order?.table_capacity, order?.lines]);

  useEffect(() => {
    if (seatPick && !seatOptions.includes(seatPick)) {
      setSeatPick("");
    }
  }, [seatOptions, seatPick]);

  function resetAddSheet() {
    setPickItem(null);
    setPickQtys({});
  }

  function closeAddSheet() {
    if (busy) return;
    resetAddSheet();
  }

  function setVariantQty(key: string, next: number) {
    const qty = Math.max(0, Math.min(99, Math.floor(next)));
    setPickQtys((prev) => ({ ...prev, [key]: qty }));
  }

  async function confirmAdd() {
    if (!pickItem || !order) return;
    const item = pickItem;

    type Entry = { variant: MenuVariant | null; qty: number; label: string };
    const entries: Entry[] = [];

    if (item.variants.length > 1) {
      for (const v of item.variants) {
        const qty = pickQtys[v.id] ?? 0;
        if (qty > 0) {
          entries.push({
            variant: v,
            qty,
            label: `${qty}× ${v.name}`,
          });
        }
      }
      if (entries.length === 0) {
        setError("Set quantity on at least one size");
        return;
      }
    } else {
      const qty = Math.max(1, pickQtys._ ?? 1);
      const variant = item.variants[0] ?? null;
      entries.push({
        variant,
        qty,
        label: `${qty}× ${item.name}`,
      });
    }

    setBusy(true);
    setError(null);
    try {
      let queued = false;
      // Use latest order id for path; body always uses same order.id
      for (const entry of entries) {
        const result = await mutateOrQueue<Order>({
          path: `/orders/${order.id}/lines/`,
          method: "POST",
          body: {
            menu_item_id: item.id,
            variant_id: entry.variant?.id ?? null,
            quantity: String(entry.qty),
            seat: seatPick,
          },
          kind: "order.add_line",
        });
        if ("queued" in result && result.queued) {
          queued = true;
          continue;
        }
        setOrder(result.data);
      }
      setSelectedIds(new Set());
      if (queued) {
        setNote("Offline — line(s) queued. Syncs when online.");
      } else {
        setNote(`Added ${entries.map((e) => e.label).join(", ")}`);
      }
      resetAddSheet();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Add failed");
    } finally {
      setBusy(false);
    }
  }

  async function changeLineQty(lineId: string, nextQty: number) {
    if (!order) return;
    const qty = Math.max(1, Math.min(99, Math.floor(nextQty)));
    const line = order.lines.find((l) => l.id === lineId);
    if (line && line.status !== "pending" && qty < Number(line.quantity)) {
      // Fired line: server needs a reason + manager PIN (void_line) — ask first.
      setError(null);
      setQtyCut({ id: lineId, name: line.name_snapshot, from: Number(line.quantity), to: qty });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await mutateOrQueue<Order>({
        path: `/orders/lines/${lineId}/quantity/`,
        method: "POST",
        body: { quantity: String(qty) },
        kind: "order.set_line_quantity",
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — qty change queued. Syncs when online.");
        setOrder((prev) => {
          if (!prev) return prev;
          return {
            ...prev,
            lines: prev.lines.map((l) =>
              l.id === lineId ? { ...l, quantity: String(qty) } : l,
            ),
          };
        });
        return;
      }
      setOrder(result.data);
      setNote(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Qty update failed");
    } finally {
      setBusy(false);
    }
  }

  async function confirmQtyCut(reason: string) {
    if (!qtyCut) return;
    const target = qtyCut;
    setBusy(true);
    setError(null);
    try {
      // Online only: a queued replay could not carry the manager approval.
      const o = await withManagerApproval(
        "void_line",
        (headers) =>
          api<Order>(`/orders/lines/${target.id}/quantity/`, {
            method: "POST",
            body: { quantity: String(target.to), reason },
            headers,
          }),
        {
          objectType: "OrderLine",
          objectId: target.id,
          description: `Reduce ${target.name} ${target.from} → ${target.to} · ${reason}`,
        },
      );
      setOrder(o);
      setQtyCut(null);
      setNote(`Reduced ${target.name} to ${target.to}`);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(err instanceof ApiError ? err.message : "Qty update failed");
    } finally {
      setBusy(false);
    }
  }

  function onTapAdd(item: MenuItem) {
    if (!canAdd || busy) return;
    setError(null);
    setPickItem(item);
    if (item.variants.length > 1) {
      // Each size starts at 0 — set Half=4 without touching Full
      const next: Record<string, number> = {};
      for (const v of item.variants) next[v.id] = 0;
      setPickQtys(next);
    } else {
      setPickQtys({ _: 1 });
    }
  }

  const pickTotalQty = useMemo(() => {
    if (!pickItem) return 0;
    if (pickItem.variants.length > 1) {
      return pickItem.variants.reduce(
        (sum, v) => sum + (pickQtys[v.id] ?? 0),
        0,
      );
    }
    return pickQtys._ ?? 0;
  }, [pickItem, pickQtys]);

  function priceHint(item: MenuItem): string {
    if (item.variants.length === 0) return money(item.base_price);
    if (item.variants.length === 1) {
      return `${money(item.variants[0].price)} · ${item.variants[0].name}`;
    }
    const prices = item.variants.map((v) => Number(v.price));
    const lo = Math.min(...prices);
    const hi = Math.max(...prices);
    return lo === hi ? money(lo) : `${money(lo)}–${money(hi)}`;
  }

  async function sendKitchen() {
    if (!order) return;
    setBusy(true);
    setError(null);
    try {
      const result = await mutateOrQueue<Order>({
        path: `/orders/${order.id}/send-kitchen/`,
        method: "POST",
        body: {},
        kind: "order.send_kitchen",
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — send-kitchen queued.");
        return;
      }
      setOrder(result.data);
      setNote(
        order.status === "open"
          ? "Sent to kitchen"
          : `Fired ${pendingCount} new line(s) to kitchen`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Send failed");
    } finally {
      setBusy(false);
    }
  }

  function cancelTicket() {
    if (!order) return;
    setCancelSheetOpen(true);
  }

  async function confirmCancelTicket(reason: string) {
    if (!order) return;
    setBusy(true);
    setError(null);
    try {
      // Fired orders need a manager PIN (manager-approval.md).
      await withManagerApproval(
        "cancel_order",
        (headers) =>
          api<Order>(`/orders/${order.id}/cancel/`, { method: "POST", body: { reason }, headers }),
        { objectType: "Order", objectId: order.id, description: `Cancel ${order.number} · ${reason}` },
      );
      setCancelSheetOpen(false);
      setNote("Order cancelled");
      window.setTimeout(() => router.push("/pos/floor"), 700);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(err instanceof ApiError ? err.message : "Cancel failed");
    } finally {
      setBusy(false);
    }
  }

  async function refreshInvoice(invoiceId: string) {
    const inv = await api<Invoice>(`/billing/invoices/${invoiceId}/`);
    setInvoice(inv);
    setPayAmount(inv.amount_due ?? "0.00");
    if (inv.status === "open") syncPricingForm(inv);
    return inv;
  }

  async function applyPricing() {
    if (!invoice || invoice.status !== "open") return;
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string> = {
        discount_type: discType,
        discount_reason: discReason.trim(),
        service_charge_type: scType,
      };
      if (discType !== "none") {
        body.discount_value = discValue.trim() || "0";
      }
      if (scType !== "none") {
        body.service_charge_value = scValue.trim() || "0";
      }
      // Adding/increasing a discount needs a manager PIN; removing does not.
      const inv = await withManagerApproval(
        "discount",
        (headers) =>
          api<Invoice>(`/billing/invoices/${invoice.id}/pricing/`, { method: "POST", body, headers }),
        {
          // Token covers this bill and the configured value (discounts.md).
          objectType: "Invoice",
          objectId: invoice.id,
          amount: discType !== "none" ? discValue.trim() || "0" : undefined,
          amountUnit: discType === "percent" ? "percent" : "money",
          description: `Discount ${discType === "percent" ? `${discValue.trim()}%` : discType === "fixed" ? formatCurrency(discValue.trim() || "0", invoice.currency_code || currency) : ""} on ${isProvisionalNumber(invoice.number) ? "open bill" : invoice.number}${discReason.trim() ? ` · ${discReason.trim()}` : ""}`,
        },
      );
      setInvoice(inv);
      setPayAmount(inv.amount_due ?? inv.total);
      syncPricingForm(inv);
      setNote(`Pricing updated — due ${formatCurrency(inv.amount_due ?? inv.total, inv.currency_code || currency)}`);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(err instanceof ApiError ? err.message : "Pricing update failed");
    } finally {
      setBusy(false);
    }
  }

  async function billLines(body: { line_ids?: string[]; seat?: string }) {
    if (!order) throw new Error("No order");

    const pickLines = () => {
      let lines = order.lines.filter(
        (l) => l.status !== "void" && !lineHasInvoice(l),
      );
      if (body.line_ids) {
        const set = new Set(body.line_ids);
        lines = lines.filter((l) => set.has(l.id));
      }
      if ("seat" in body) {
        const seat = (body.seat || "").trim();
        lines = lines.filter((l) => (l.seat || "") === seat);
      }
      return lines;
    };

    const client_uuid = newClientUuid();
    const result = await mutateOrQueue<Order>({
      path: `/orders/${order.id}/bill/`,
      method: "POST",
      body: { ...body, client_uuid },
      kind: "order.bill",
      client_uuid,
    });

    if ("queued" in result && result.queued) {
      const lines = pickLines();
      if (lines.length === 0) throw new Error("No billable lines");
      const subtotal = lines.reduce(
        (s, l) => s + Number(l.quantity) * Number(l.unit_price),
        0,
      );
      // Offline ESTIMATE only (default 5%, rupee-rounded like the server); the real GST
      // bill replaces it as soon as the queued order.bill syncs.
      const tax = Math.round(subtotal * 0.05 * 100) / 100;
      const exact = Math.round((subtotal + tax) * 100) / 100;
      const total = Math.round(exact);
      const provisional: Invoice = {
        id: client_uuid,
        number: "OFFLINE",
        status: "open",
        subtotal: subtotal.toFixed(2),
        tax_amount: tax.toFixed(2),
        total: total.toFixed(2),
        round_off: (total - exact).toFixed(2),
        amount_paid: "0.00",
        amount_due: total.toFixed(2),
        payments: [],
      };
      setOrder({
        ...order,
        invoice: client_uuid,
        lines: order.lines.map((l) =>
          lines.some((x) => x.id === l.id) ? { ...l, invoice: client_uuid } : l,
        ),
      });
      setSelectedIds(new Set());
      setInvoice(provisional);
      setPayAmount(provisional.amount_due ?? provisional.total);
      return provisional;
    }

    setOrder(result.data);
    setSelectedIds(new Set());
    if (!result.data.invoice) throw new Error("No invoice on order");
    return refreshInvoice(result.data.invoice);
  }

  async function openBillSelected() {
    if (!order || selectedIds.size === 0) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const inv = await billLines({ line_ids: Array.from(selectedIds) });
      setNote(
        inv.number === "OFFLINE"
          ? "Offline bill (estimate) — pay/close queues until sync"
          : "Bill open — add payments, then close",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  async function openBillSeat(seat: string) {
    if (!order) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const inv = await billLines({ seat });
      setNote(
        inv.number === "OFFLINE"
          ? `Offline bill for seat ${seat || "—"} — syncs when online`
          : `Bill open for seat ${seat || "—"}`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  async function openBillAll() {
    if (!order) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const inv = await billLines({});
      setNote(
        inv.number === "OFFLINE"
          ? "Offline full bill (estimate) — pay/close queues until sync"
          : "Full bill open — add payments, then close",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  async function addPayment() {
    if (!order) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      if (!invoice) throw new Error("Open a bill first");
      const due = Number(invoice.amount_due ?? invoice.total);
      const amount = payAmount.trim() ? Number(payAmount) : due;
      if (!(amount > 0) || amount > due + 1e-9) {
        throw new Error(`Enter amount between 0.01 and ${due.toFixed(2)}`);
      }
      // Same key on retry of this attempt → server never records it twice.
      const payKey = paymentAttemptKey(invoice.id, payMethod, amount.toFixed(2));
      const result = await mutateOrQueue({
        path: `/billing/invoices/${invoice.id}/payments/`,
        method: "POST",
        body: {
          method: payMethod,
          amount: amount.toFixed(2),
          reference: payMethod === "upi" ? upiRef.trim() : "",
          idempotency_key: payKey,
        },
        kind: "billing.pay",
        client_uuid: payKey,
      });
      settlePaymentAttempt(invoice.id, payMethod, amount.toFixed(2));
      if ("queued" in result && result.queued) {
        setNote("Offline — payment queued. Syncs when online.");
        return;
      }
      const next = await refreshInvoice(invoice.id);
      const left = Number(next.amount_due ?? 0);
      setNote(
        left <= 0
          ? "Fully paid — tap Close bill"
          : `Paid · due ${money(left)}`,
      );
    } catch (err) {
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        if (invoice) void refreshInvoice(invoice.id).catch(() => undefined);
        return;
      }
      setError(err instanceof ApiError ? err.message : "Payment failed");
    } finally {
      setBusy(false);
    }
  }

  async function afterInvoiceClosed(closedInvoiceId: string) {
    const o = await api<Order>(`/orders/${orderId}/`);
    setOrder(o);
    const still = o.lines.some(
      (l) => l.status !== "void" && !lineHasInvoice(l),
    );
    if (still) {
      const left = o.lines.filter(
        (l) => l.status !== "void" && !lineHasInvoice(l),
      );
      setInvoice(null);
      setPayAmount("");
      setSelectedIds(new Set(left.map((l) => l.id)));
      setNote(
        `Paid bill closed. ${left.length} item(s) left — Bill selected / Bill seat, then pay.`,
      );
      return;
    }
    router.push(`/pos/receipt/${closedInvoiceId}`);
  }

  async function closeBill() {
    if (!invoice) return;
    setBusy(true);
    setError(null);
    try {
      const result = await mutateOrQueue({
        path: `/billing/invoices/${invoice.id}/close/`,
        method: "POST",
        body: {},
        kind: "billing.close",
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — close bill queued. Syncs when online.");
        return;
      }
      await afterInvoiceClosed(invoice.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Close failed");
    } finally {
      setBusy(false);
    }
  }

  async function payRemainingAndClose() {
    if (!order || !invoice) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const due = Number(invoice.amount_due ?? invoice.total);
      if (due > 0) {
        const payKey = paymentAttemptKey(invoice.id, payMethod, due.toFixed(2));
        const pay = await mutateOrQueue({
          path: `/billing/invoices/${invoice.id}/payments/`,
          method: "POST",
          body: {
            method: payMethod,
            amount: due.toFixed(2),
            reference: payMethod === "upi" ? upiRef.trim() : "",
            idempotency_key: payKey,
          },
          kind: "billing.pay",
          client_uuid: payKey,
        });
        settlePaymentAttempt(invoice.id, payMethod, due.toFixed(2));
        if ("queued" in pay && pay.queued) {
          const closeQ = await mutateOrQueue({
            path: `/billing/invoices/${invoice.id}/close/`,
            method: "POST",
            body: {},
            kind: "billing.close",
          });
          setNote(
            "queued" in closeQ && closeQ.queued
              ? "Offline — pay + close queued. Syncs when online."
              : "Offline — payment queued.",
          );
          return;
        }
      }
      const close = await mutateOrQueue({
        path: `/billing/invoices/${invoice.id}/close/`,
        method: "POST",
        body: {},
        kind: "billing.close",
      });
      if ("queued" in close && close.queued) {
        setNote("Offline — close bill queued. Syncs when online.");
        return;
      }
      await afterInvoiceClosed(invoice.id);
    } catch (err) {
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        return;
      }
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  function toggleLine(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function openVoidSheet(lineId: string, name: string) {
    setError(null);
    setVoidTarget({ id: lineId, name });
    setVoidReason("");
  }

  function closeVoidSheet() {
    if (busy) return;
    setVoidTarget(null);
    setVoidReason("");
  }

  async function confirmVoid() {
    if (!voidTarget) return;
    const reason = voidReason.trim();
    if (reason.length < 3) {
      setError("Void reason required (min 3 characters)");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      // Lines already sent to kitchen need a manager PIN.
      const o = await withManagerApproval(
        "void_line",
        (headers) =>
          api<Order>(`/orders/lines/${voidTarget.id}/void/`, { method: "POST", body: { reason }, headers }),
        {
          objectType: "OrderLine",
          objectId: voidTarget.id,
          description: `Void ${voidTarget.name} · ${reason}`,
        },
      );
      setOrder(o);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        next.delete(voidTarget.id);
        return next;
      });
      setNote(`Voided: ${voidTarget.name}`);
      setVoidTarget(null);
      setVoidReason("");
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(err instanceof ApiError ? err.message : "Void failed");
    } finally {
      setBusy(false);
    }
  }

  async function discardOpenBill(): Promise<boolean> {
    if (!invoice || invoice.status !== "open") return true;
    const paid = Number(invoice.amount_paid ?? 0);
    if (paid > 0) {
      setError(
        "This bill has payments — finish Pay due · close (cannot discard).",
      );
      return false;
    }
    setBusy(true);
    setError(null);
    try {
      const invoiceId = invoice.id;
      // No manager PIN: an open bill has no fiscal number yet (assigned at close), so
      // discarding it leaves no gap. The server audits every discard.
      await api(`/billing/invoices/${invoiceId}/discard/`, { method: "POST", body: {} });
      await load();
      setNote("Open bill discarded — pick seats/items again.");
      return true;
    } catch (err) {
      if (isApprovalCancelled(err)) return false;
      if (isInvoiceLocked(err)) {
        setError(invoiceLockedMessage(err));
        return false;
      }
      setError(err instanceof ApiError ? err.message : "Discard failed");
      return false;
    } finally {
      setBusy(false);
    }
  }

  function onBackToFloor(e: React.MouseEvent) {
    if (!invoiceOpen || !invoice) return;
    e.preventDefault();
    setLeavePrompt(Number(invoice.amount_paid ?? 0) > 0 ? "paid" : "discard");
  }

  async function confirmLeave() {
    const kind = leavePrompt;
    if (kind === "paid") {
      setLeavePrompt(null);
      router.push("/pos/floor");
      return;
    }
    const discarded = await discardOpenBill();
    setLeavePrompt(null);
    if (discarded) router.push("/pos/floor");
  }

  const amountDue = Number(invoice?.amount_due ?? invoice?.total ?? 0);
  const amountPaid = Number(invoice?.amount_paid ?? 0);
  const canCloseBill = canPay && amountDue <= 0;
  const seatsOnTicket = useMemo(() => {
    const s = new Set<string>();
    for (const l of unbilledLines) {
      if (l.seat) s.add(l.seat);
    }
    return Array.from(s).sort();
  }, [unbilledLines]);

  const categoryRail = useMemo(() => {
    const itemThumbByCategory = new Map<string, string>();
    for (const item of menu) {
      const src = resolveMediaUrl(item.image_url);
      if (!src || !item.category_name) continue;
      if (!itemThumbByCategory.has(item.category_name)) {
        itemThumbByCategory.set(item.category_name, src);
      }
    }

    const rows =
      categories.length > 0
        ? categories.map((c) => ({
            key: c.name,
            label: c.name,
            image_url:
              resolveMediaUrl(c.image_url) ||
              itemThumbByCategory.get(c.name) ||
              categorySampleUrl(c.name),
          }))
        : Array.from(
            new Set(menu.map((m) => m.category_name).filter(Boolean)),
          )
            .sort()
            .map((name) => ({
              key: name,
              label: name,
              image_url:
                itemThumbByCategory.get(name) || categorySampleUrl(name),
            }));

    return rows;
  }, [categories, menu]);

  const filteredMenu = useMemo(() => {
    const q = menuQuery.trim().toLowerCase();
    return menu.filter((item) => {
      if (menuCategory !== "all" && item.category_name !== menuCategory) {
        return false;
      }
      if (q && !item.name.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [menu, menuCategory, menuQuery]);

  const sendLabel =
    order?.status === "open" || !order
      ? "Send kitchen"
      : `Fire new (${pendingCount})`;

  return (
    <div className="app-shell">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>
              {isTakeaway ? "Takeaway" : "Table"} · {seatLabel} ·{" "}
              {session.ready ? session.slug || "—" : "…"}
            </span>
          </div>
        </div>
        <Link className="btn btn-ghost" href="/pos/floor" onClick={onBackToFloor}>
          Back to floor
        </Link>
      </header>
      <main className="main main--ticket">
        {error ? <div className="error">{error}</div> : null}
        {note ? (
          <div
            className="panel"
            style={{ marginBottom: "1rem", background: "#dff3ec", color: "var(--mint)" }}
          >
            {note}
          </div>
        ) : null}
        <div className="ticket-layout ticket-layout--browse">
          <aside className="cat-rail" aria-label="Menu categories">
            <button
              type="button"
              className={`cat-rail__item${menuCategory === "all" ? " is-active" : ""}`}
              disabled={busy || !canAdd}
              onClick={() => setMenuCategory("all")}
            >
              <span className="cat-rail__thumb cat-rail__thumb--all" aria-hidden>
                All
              </span>
              <span className="cat-rail__label">All</span>
            </button>
            {categoryRail.map((cat) => (
              <button
                key={cat.key}
                type="button"
                className={`cat-rail__item${
                  menuCategory === cat.key ? " is-active" : ""
                }`}
                disabled={busy || !canAdd}
                onClick={() => setMenuCategory(cat.key)}
              >
                <PosThumb
                  className="cat-rail__thumb"
                  fallbackClassName="cat-rail__thumb--fallback"
                  src={cat.image_url}
                  fallback={cat.label.slice(0, 1)}
                />
                <span className="cat-rail__label">{cat.label}</span>
              </button>
            ))}
          </aside>

          <section className="panel ticket-browse">
            <div className="ticket-browse__toolbar">
              <label className="ticket-search">
                <span className="sr-only">Search menu</span>
                <input
                  type="search"
                  placeholder="Search items…"
                  value={menuQuery}
                  disabled={busy || !canAdd}
                  onChange={(e) => setMenuQuery(e.target.value)}
                  autoComplete="off"
                />
              </label>
              <div className="pay-methods pay-methods--seats" role="group" aria-label="Seat for new items">
                {seatOptions.map((s) => (
                  <button
                    key={s || "none"}
                    type="button"
                    className={`pay-chip${seatPick === s ? " is-active" : ""}`}
                    disabled={busy || !canAdd}
                    onClick={() => setSeatPick(s)}
                  >
                    {s ? `Seat ${s}` : "No seat"}
                  </button>
                ))}
              </div>
            </div>
            {filteredMenu.length === 0 ? (
              <p className="muted" style={{ marginTop: "1rem" }}>
                No items match{menuQuery.trim() ? ` “${menuQuery.trim()}”` : ""}.
              </p>
            ) : (
              <div className="menu-grid">
                {filteredMenu.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="menu-tile"
                    disabled={busy || !canAdd}
                    onClick={() => onTapAdd(item)}
                  >
                    {item.image_url ? (
                      <PosThumb
                        className="menu-tile__img"
                        fallbackClassName="menu-tile__img--fallback"
                        src={item.image_url}
                        fallback={item.name.slice(0, 1)}
                      />
                    ) : null}
                    <span className="menu-tile__name">{item.name}</span>
                    <span className="menu-tile__meta">
                      {item.variants.length > 1 ? "pick size · " : ""}
                      {priceHint(item)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </section>

          <section className="panel ticket-check">
            <h2>{order?.number || "Ticket"}</h2>
            <p className="muted">
              Status: {order ? ORDER_STATUS_LABEL[order.status] || order.status.replace(/_/g, " ") : "…"}
            </p>
            <ul className="lines">
              {(order?.lines || []).map((line) => {
                const onBill = lineHasInvoice(line);
                const voided = line.status === "void";
                const selectable = !onBill && !voided;
                // Show for any unbilled active line — open invoice on other lines OK
                const canVoid =
                  !voided && !onBill && !cancelled && !fullyBilled;
                const canChangeQty = canVoid && !invoiceOpen;
                const qtyNum = Math.max(1, Math.round(Number(line.quantity)) || 1);
                return (
                  <li
                    key={line.id}
                    style={
                      voided
                        ? { opacity: 0.55, textDecoration: "line-through" }
                        : undefined
                    }
                  >
                    <span className="ticket-line-main">
                      <span className="ticket-line-check">
                        {selectable ? (
                          <input
                            type="checkbox"
                            checked={selectedIds.has(line.id)}
                            disabled={busy || invoiceOpen}
                            onChange={() => toggleLine(line.id)}
                            aria-label={`Select ${line.name_snapshot}`}
                          />
                        ) : (
                          <span className="muted">{onBill ? "·" : ""}</span>
                        )}
                      </span>
                      <span className="ticket-line-copy" title={line.name_snapshot}>
                        <span className="ticket-line-name">{line.name_snapshot}</span>
                        <span className="ticket-line-meta">
                          {line.status}
                          {line.seat ? ` · seat ${line.seat}` : ""}
                          {onBill ? " · on bill" : ""}
                          {voided && line.void_reason
                            ? ` · ${line.void_reason}`
                            : ""}
                        </span>
                      </span>
                    </span>
                    <span className="ticket-line-actions">
                      {canChangeQty ? (
                        <div
                          className="qty-row qty-row--inline qty-row--ticket"
                          role="group"
                          aria-label={`${line.name_snapshot} quantity`}
                        >
                          <button
                            type="button"
                            className="qty-step"
                            disabled={busy || qtyNum <= 1}
                            aria-label="Decrease quantity"
                            onClick={() => void changeLineQty(line.id, qtyNum - 1)}
                          >
                            −
                          </button>
                          <span className="qty-value" aria-live="polite">
                            {qtyNum}
                          </span>
                          <button
                            type="button"
                            className="qty-step"
                            disabled={busy || qtyNum >= 99}
                            aria-label="Increase quantity"
                            onClick={() => void changeLineQty(line.id, qtyNum + 1)}
                          >
                            +
                          </button>
                        </div>
                      ) : (
                        <span className="ticket-line-qty-fallback">
                          {Number(line.quantity)}×
                        </span>
                      )}
                      {canVoid ? (
                        <button
                          type="button"
                          className="btn btn-void"
                          disabled={busy}
                          title="Void line"
                          aria-label={`Void ${line.name_snapshot}`}
                          onClick={() => openVoidSheet(line.id, line.name_snapshot)}
                        >
                          <svg
                            width="16"
                            height="16"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2.2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden
                          >
                            <polyline points="3 6 5 6 21 6" />
                            <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                            <line x1="10" y1="11" x2="10" y2="17" />
                            <line x1="14" y1="11" x2="14" y2="17" />
                          </svg>
                        </button>
                      ) : (
                        <span className="ticket-line-void-spacer" aria-hidden />
                      )}
                      <strong className="ticket-line-price">
                        {money(Number(line.quantity) * Number(line.unit_price))}
                      </strong>
                    </span>
                  </li>
                );
              })}
            </ul>
            {/* Once a bill exists its summary below shows the sub total — no second row. */}
            {!invoice ? (
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  marginTop: "0.85rem",
                  fontFamily: "var(--font-display), sans-serif",
                  fontSize: "1.25rem",
                }}
              >
                <span>Subtotal</span>
                <span>{money(lineTotal)}</span>
              </div>
            ) : null}

            {invoice ? (
              <div style={{ marginTop: "0.85rem" }}>
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.5rem",
                    fontFamily: "var(--font-display), sans-serif",
                    fontSize: "1.15rem",
                  }}
                >
                  <span>{isProvisionalNumber(invoice.number) ? "Open bill (draft)" : `Invoice ${invoice.number}`}</span>
                  {invoiceOpen && invoice.number !== "OFFLINE" ? (
                    <Link
                      className="btn btn-ghost"
                      style={{ minHeight: 44, display: "inline-flex", alignItems: "center", fontSize: "0.9rem" }}
                      href={`/pos/receipt/${invoice.id}`}
                    >
                      Print pre-bill
                    </Link>
                  ) : null}
                </div>
                <BillSummary invoice={invoice} amountPaid={amountPaid} amountDue={amountDue} />
                {(invoice.payments || []).length > 0 ? (
                  <ul className="lines" style={{ marginTop: "0.5rem" }}>
                    {invoice.payments!.map((p) => (
                      <li key={p.id}>
                        <span>
                          {p.method.toUpperCase()}
                          {p.reference ? (
                            <span className="muted"> · {p.reference}</span>
                          ) : null}
                        </span>
                        <strong>{money(p.amount)}</strong>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}

            {invoiceOpen && invoice ? (
              <BuyerDetailsButton invoice={invoice} disabled={!canPay} onUpdated={setInvoice} />
            ) : null}

            {invoiceOpen && invoice ? (
              <div className="pricing-box">
                <p className="pricing-box__title">Discount / service</p>
                <div className="pricing-row">
                  <label htmlFor="disc-type">Discount</label>
                  <select
                    id="disc-type"
                    value={discType}
                    disabled={busy}
                    onChange={(e) =>
                      setDiscType(e.target.value as "none" | "percent" | "fixed")
                    }
                  >
                    <option value="none">None</option>
                    <option value="percent">Percent %</option>
                    <option value="fixed">Fixed amount</option>
                  </select>
                  {discType !== "none" ? (
                    <input
                      inputMode="decimal"
                      value={discValue}
                      disabled={busy}
                      placeholder={discType === "percent" ? "10" : "50"}
                      aria-label="Discount value"
                      onChange={(e) => setDiscValue(e.target.value)}
                    />
                  ) : null}
                </div>
                {discType !== "none" ? (
                  <div className="field" style={{ marginTop: "0.5rem", marginBottom: 0 }}>
                    <label htmlFor="disc-reason">Reason</label>
                    <div className="disc-reason-chips" role="group" aria-label="Preset discount reasons">
                      {DISCOUNT_REASONS.map((r) => (
                        <button
                          key={r}
                          type="button"
                          className="disc-reason-chip"
                          aria-pressed={discReason === r}
                          disabled={busy}
                          onClick={() => setDiscReason(r)}
                        >
                          {r}
                        </button>
                      ))}
                    </div>
                    <input
                      id="disc-reason"
                      value={discReason}
                      disabled={busy}
                      placeholder="Or type a reason"
                      onChange={(e) => setDiscReason(e.target.value)}
                    />
                  </div>
                ) : null}
                <div className="pricing-row" style={{ marginTop: "0.55rem" }}>
                  <label htmlFor="sc-type">Service</label>
                  <select
                    id="sc-type"
                    value={scType}
                    disabled={busy}
                    onChange={(e) =>
                      setScType(e.target.value as "none" | "percent" | "fixed")
                    }
                  >
                    <option value="none">None</option>
                    <option value="percent">Percent %</option>
                    <option value="fixed">Fixed amount</option>
                  </select>
                  {scType !== "none" ? (
                    <input
                      inputMode="decimal"
                      value={scValue}
                      disabled={busy}
                      placeholder={scType === "percent" ? "5" : "20"}
                      aria-label="Service charge value"
                      onChange={(e) => setScValue(e.target.value)}
                    />
                  ) : null}
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  style={{ width: "100%", marginTop: "0.65rem" }}
                  disabled={busy}
                  onClick={() => void applyPricing()}
                >
                  Apply pricing
                </button>
              </div>
            ) : null}

            <div className="pay-methods" role="group" aria-label="Payment method">
              {(["cash", "upi", "card"] as PayMethod[]).map((m) => (
                <button
                  key={m}
                  type="button"
                  className={`pay-chip${payMethod === m ? " is-active" : ""}`}
                  disabled={busy || !canPay}
                  onClick={() => setPayMethod(m)}
                >
                  {m.toUpperCase()}
                </button>
              ))}
            </div>
            {invoice && amountDue > 0 ? (
              <div className="field" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                <label htmlFor="pay-amount">Pay amount</label>
                <input
                  id="pay-amount"
                  inputMode="decimal"
                  value={payAmount}
                  onChange={(e) => setPayAmount(e.target.value)}
                  placeholder={amountDue.toFixed(2)}
                  disabled={busy || !canPay}
                />
              </div>
            ) : null}
            {payMethod === "upi" ? (
              <div className="field" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                <label htmlFor="upi-ref">UPI reference (optional)</label>
                <input
                  id="upi-ref"
                  value={upiRef}
                  onChange={(e) => setUpiRef(e.target.value)}
                  placeholder="Txn id / last 4"
                  disabled={busy || !canPay}
                />
              </div>
            ) : null}

            {invoiceOpen ? (
              <p className="muted" style={{ marginTop: "0.75rem" }}>
                Finish <strong>Pay due · close</strong> for this invoice first.
                Then bill the other seat. Stay on this ticket (or come back to
                the same table).
              </p>
            ) : unbilledLines.length > 0 ? (
              <p className="muted" style={{ marginTop: "0.75rem" }}>
                Check items (or Bill seat), then open bill. Nothing auto-selected.
              </p>
            ) : null}

            <div className="actions">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy || !canSendKitchen}
                onClick={() => void sendKitchen()}
              >
                {sendLabel}
              </button>
              {!invoiceOpen && unbilledLines.length > 0 && !roleCanBill ? (
                <p className="muted" style={{ marginTop: "0.75rem" }}>
                  Waiters cannot create bills in this shop. Ask a cashier or
                  manager.
                </p>
              ) : null}
              {!invoiceOpen && unbilledLines.length > 0 && roleCanBill ? (
                <>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={busy || !canBillSelection}
                    onClick={() => void openBillSelected()}
                  >
                    Bill selected ({selectedIds.size})
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={busy || !canBillAll}
                    onClick={() => void openBillAll()}
                  >
                    Bill all unbilled
                  </button>
                  {seatsOnTicket.map((s) => (
                    <button
                      key={s}
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => void openBillSeat(s)}
                    >
                      Bill seat {s}
                    </button>
                  ))}
                </>
              ) : null}
              {invoiceOpen && invoice && amountDue > 0 ? (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy || !canPay}
                  onClick={() => void addPayment()}
                >
                  Add {payMethod} pay
                </button>
              ) : null}
              {canCloseBill ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() => void closeBill()}
                >
                  Close bill
                </button>
              ) : invoiceOpen ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || !canPay}
                  onClick={() => void payRemainingAndClose()}
                >
                  Pay due · close
                </button>
              ) : null}
              {invoiceOpen && Number(invoice?.amount_paid ?? 0) <= 0 ? (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={() => void discardOpenBill()}
                >
                  Discard bill
                </button>
              ) : null}
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy || !canCancel}
                onClick={() => void cancelTicket()}
              >
                Cancel ticket
              </button>
            </div>
          </section>
        </div>
      </main>

      {pickItem ? (
        <div
          className="variant-sheet-backdrop"
          role="presentation"
          onClick={closeAddSheet}
        >
          <div
            className="variant-sheet panel"
            role="dialog"
            aria-modal="true"
            aria-label={`Add ${pickItem.name}`}
            onClick={(e) => e.stopPropagation()}
          >
            <h2 style={{ marginTop: 0 }}>{pickItem.name}</h2>
            <p className="muted" style={{ marginTop: "-0.35rem" }}>
              {pickItem.variants.length > 1
                ? "Set qty per size (Half and Full are separate)"
                : "Set quantity, then add"}
            </p>
            {pickItem.variants.length > 1 ? (
              <div className="variant-choices">
                {pickItem.variants.map((v) => {
                  const qty = pickQtys[v.id] ?? 0;
                  return (
                    <div key={v.id} className="variant-qty-row">
                      <div className="variant-qty-meta">
                        <span>{v.name}</span>
                        <strong>{money(v.price)}</strong>
                      </div>
                      <div
                        className="qty-row qty-row--inline"
                        role="group"
                        aria-label={`${v.name} quantity`}
                      >
                        <button
                          type="button"
                          className="qty-step"
                          disabled={busy || qty <= 0}
                          aria-label={`Decrease ${v.name} quantity`}
                          onClick={() => setVariantQty(v.id, qty - 1)}
                        >
                          −
                        </button>
                        <span className="qty-value" aria-live="polite">
                          {qty}
                        </span>
                        <button
                          type="button"
                          className="qty-step"
                          disabled={busy || qty >= 99}
                          aria-label={`Increase ${v.name} quantity`}
                          onClick={() => setVariantQty(v.id, qty + 1)}
                        >
                          +
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <>
                {pickItem.variants.length === 1 ? (
                  <p className="muted" style={{ marginTop: "0.65rem" }}>
                    {pickItem.variants[0].name} · {money(pickItem.variants[0].price)}
                  </p>
                ) : (
                  <p className="muted" style={{ marginTop: "0.65rem" }}>
                    {money(pickItem.base_price)}
                  </p>
                )}
                <div className="qty-row" role="group" aria-label="Quantity">
                  <button
                    type="button"
                    className="qty-step"
                    disabled={busy || (pickQtys._ ?? 1) <= 1}
                    aria-label="Decrease quantity"
                    onClick={() =>
                      setVariantQty("_", Math.max(1, (pickQtys._ ?? 1) - 1))
                    }
                  >
                    −
                  </button>
                  <span className="qty-value" aria-live="polite">
                    {pickQtys._ ?? 1}
                  </span>
                  <button
                    type="button"
                    className="qty-step"
                    disabled={busy || (pickQtys._ ?? 1) >= 99}
                    aria-label="Increase quantity"
                    onClick={() =>
                      setVariantQty("_", Math.min(99, (pickQtys._ ?? 1) + 1))
                    }
                  >
                    +
                  </button>
                </div>
                <div className="qty-chips" role="group" aria-label="Quick quantity">
                  {[1, 2, 3, 4, 5, 6].map((n) => (
                    <button
                      key={n}
                      type="button"
                      className={`qty-chip${
                        (pickQtys._ ?? 1) === n ? " is-active" : ""
                      }`}
                      disabled={busy}
                      onClick={() => setVariantQty("_", n)}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              </>
            )}
            <div
              style={{
                display: "flex",
                gap: "0.5rem",
                marginTop: "0.85rem",
              }}
            >
              <button
                type="button"
                className="btn btn-ghost"
                style={{ flex: 1 }}
                disabled={busy}
                onClick={closeAddSheet}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                style={{ flex: 1 }}
                disabled={busy || pickTotalQty < 1}
                onClick={() => void confirmAdd()}
              >
                Add{pickTotalQty > 0 ? ` ${pickTotalQty}×` : ""}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {voidTarget ? (
        <div
          className="variant-sheet-backdrop"
          role="presentation"
          onClick={closeVoidSheet}
        >
          <div
            className="variant-sheet panel"
            role="dialog"
            aria-modal="true"
            aria-labelledby="void-sheet-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 id="void-sheet-title" style={{ marginTop: 0 }}>
              Void line
            </h2>
            <p className="muted" style={{ marginTop: "-0.35rem" }}>
              {voidTarget.name} — remove from ticket (needs reason)
            </p>
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem", marginTop: "0.6rem" }}>
              {VOID_REASONS.map((r) => (
                <button
                  key={r}
                  type="button"
                  className={voidReason === r ? "btn btn-primary" : "btn btn-ghost"}
                  style={{ minHeight: 44 }}
                  aria-pressed={voidReason === r}
                  disabled={busy}
                  onClick={() => setVoidReason(r)}
                >
                  {r}
                </button>
              ))}
            </div>
            <div className="field" style={{ marginTop: "0.85rem" }}>
              <label htmlFor="void-reason">Reason</label>
              <textarea
                id="void-reason"
                rows={3}
                autoFocus
                value={voidReason}
                disabled={busy}
                placeholder="Guest changed mind, wrong item…"
                onChange={(e) => setVoidReason(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                    e.preventDefault();
                    void confirmVoid();
                  }
                }}
              />
            </div>
            <div
              style={{
                display: "flex",
                gap: "0.5rem",
                marginTop: "0.85rem",
              }}
            >
              <button
                type="button"
                className="btn btn-secondary"
                style={{ flex: 1 }}
                disabled={busy}
                onClick={closeVoidSheet}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                style={{ flex: 1 }}
                disabled={busy || voidReason.trim().length < 3}
                onClick={() => void confirmVoid()}
              >
                Void item
              </button>
            </div>
          </div>
        </div>
      ) : null}
      {leavePrompt ? (
        <ConfirmSheet
          title={leavePrompt === "paid" ? "Leave with a part-paid bill?" : "Discard the open bill?"}
          confirmLabel={leavePrompt === "paid" ? "Go to floor" : "Discard & go to floor"}
          cancelLabel="Stay on bill"
          danger={leavePrompt === "discard"}
          busy={busy}
          onConfirm={() => void confirmLeave()}
          onCancel={() => setLeavePrompt(null)}
        >
          {leavePrompt === "paid"
            ? "This bill already has a payment. It stays open — come back to this table to finish."
            : "Items go back to unbilled so you can change seats or items and bill again."}
        </ConfirmSheet>
      ) : null}
      {qtyCut ? (
        <ReasonSheet
          title={`Reduce ${qtyCut.name} to ${qtyCut.to}?`}
          reasons={VOID_REASONS}
          confirmLabel="Reduce"
          danger
          busy={busy}
          error={error}
          onConfirm={(reason) => void confirmQtyCut(reason)}
          onCancel={() => setQtyCut(null)}
        >
          Already sent to the kitchen — {qtyCut.from - qtyCut.to} will be voided. A manager
          PIN may be needed.
        </ReasonSheet>
      ) : null}
      {cancelSheetOpen && order ? (
        <ReasonSheet
          title={`Cancel ${order.number}?`}
          reasons={CANCEL_REASONS}
          confirmLabel="Cancel order"
          danger
          busy={busy}
          error={error}
          onConfirm={(reason) => void confirmCancelTicket(reason)}
          onCancel={() => setCancelSheetOpen(false)}
        >
          {isTakeaway ? "All items are voided." : "All items are voided and the table is freed."}
        </ReasonSheet>
      ) : null}
    </div>
  );
}

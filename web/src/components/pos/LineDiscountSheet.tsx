"use client";

import { useId, useMemo, useRef, useState } from "react";

import { DISCOUNT_REASONS, NC_REASONS } from "@/components/pos/ReasonSheet";
import { nameWithModifiers } from "@/lib/lineModifiers";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { currencySymbol, formatCurrency, moneyUnits } from "@/lib/money";
import { api, ApiError } from "@/lib/pos/api";
import {
  LINE_DISCOUNT_OFFLINE_MESSAGE,
  lineDiscountApproval,
  lineDiscountLabel,
  lineDiscountNeedsApproval,
  lineDiscountOf,
  lineDiscountRequest,
  lineDiscountValueError,
  lineGross,
  previewLineDiscount,
  sameLineDiscount,
  sanitizeDiscountInput,
  trimNumber,
  validateLineDiscount,
  type LineDiscountKind,
  type LineDiscountType,
} from "@/lib/pos/lineDiscounts";
import { IDEMPOTENCY_HEADER, newClientUuid } from "@/lib/pos/offline/outbox";
import type { Order, OrderLine } from "@/lib/pos/types";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { isOnline, useOnline } from "@/lib/ui/useOnline";
import { useDialog } from "@/lib/useDialog";

const PERCENT_PRESETS = ["5", "10", "15", "20", "25", "50"];
const AMOUNT_PRESETS = ["10", "20", "50", "100"];

function isNetworkError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.code === "network_error");
}

/** Staff-readable text; ApiError messages already carry "(Ref: <request_id>)". */
function errorText(err: unknown): string {
  if (isNetworkError(err)) return LINE_DISCOUNT_OFFLINE_MESSAGE;
  if (err instanceof Error && err.message) return err.message;
  return "Could not update this item. Try again.";
}

/**
 * Discount / NC sheet for one ticket line (docs/v2/types/line-discounts.md § POS UI):
 * tabs **NC** · **%** · **₹** (tenant currency symbol), value with quick picks, preset
 * reasons (`NC_REASONS` / `DISCOUNT_REASONS`) + free text, a live preview of the line
 * amount, and **Remove** when the line already has an adjustment.
 *
 * Sends `POST /orders/lines/<id>/discount/` through `withManagerApproval` (`no_charge` for
 * nc, `discount` for percent / fixed, bound to the line). Online only — never queued.
 * Errors (incl. "Remove payments first") stay inside the sheet. Esc closes, Enter applies.
 */
export function LineDiscountSheet({
  line,
  currency,
  selfApproves = false,
  onClose,
  onDone,
}: {
  line: OrderLine;
  currency: string;
  /** Owner / manager: no PIN hint (the server auto-approves them). */
  selfApproves?: boolean;
  onClose: () => void;
  /** The API returns the order with the line's new fields. */
  onDone: (order: Order, message: string) => void;
}) {
  const titleId = useId();
  const subId = useId();
  const valueId = useId();
  const reasonId = useId();
  const hintId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  /** One Idempotency-Key per request body, reused if the same request is retried. */
  const keyRef = useRef<{ sig: string; key: string } | null>(null);
  const online = useOnline();

  const money = (v: string | number | null | undefined) => formatCurrency(v, currency);
  const symbol = currencySymbol(currency);
  const current = useMemo(() => lineDiscountOf(line), [line]);
  const gross = lineGross(line);
  const fullName = nameWithModifiers(line.name_snapshot, line.modifiers);
  const qty = Number(line.quantity) || 0;

  const [kind, setKind] = useState<LineDiscountKind>(current.type === "none" ? "nc" : current.type);
  const [value, setValue] = useState(
    current.type === "percent" || current.type === "fixed" ? trimNumber(current.value) : "",
  );
  const [reason, setReason] = useState(current.reason);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useDialog(sheetRef, onClose, { canClose: !busy });
  const backdrop = useBackdropDismiss(onClose, !busy);

  const draft = { type: kind as LineDiscountType, value, reason };
  const invalid = validateLineDiscount(draft);
  const unchanged = sameLineDiscount(draft, current);
  const valueOk = lineDiscountValueError(kind, value) === null;
  const preview = previewLineDiscount(gross, kind, valueOk ? value : "0");
  const needsPin = !selfApproves && lineDiscountNeedsApproval(current, draft);
  const capped = kind === "fixed" && valueOk && moneyUnits(value) > moneyUnits(gross);
  const hasCurrent = current.type !== "none";
  const reasons = kind === "nc" ? NC_REASONS : DISCOUNT_REASONS;
  const amountPresets = AMOUNT_PRESETS.filter((v) => moneyUnits(v) < moneyUnits(gross));
  const hint = !online
    ? null
    : invalid
      ? invalid
      : unchanged
        ? "No change yet."
        : needsPin
          ? "Needs a manager PIN."
          : null;

  function pickKind(next: LineDiscountKind) {
    if (busy || next === kind) return;
    setKind(next);
    setError(null);
    // Percent and money values don't carry over; the line's own value comes back on its tab.
    setValue(next === current.type && next !== "nc" ? trimNumber(current.value) : "");
  }

  async function send(type: LineDiscountType) {
    if (busy) return;
    if (!isOnline()) {
      setError(LINE_DISCOUNT_OFFLINE_MESSAGE);
      return;
    }
    if (type !== "none") {
      const msg = validateLineDiscount({ type, value, reason });
      if (msg) {
        setError(msg);
        return;
      }
    }
    const body = lineDiscountRequest(type, value, reason);
    const approval = lineDiscountApproval(line.id, type, value, current.type);
    const sig = JSON.stringify(body);
    if (keyRef.current?.sig !== sig) keyRef.current = { sig, key: newClientUuid() };
    const idemKey = keyRef.current.key;
    const label =
      type === "none" ? "" : lineDiscountLabel({ type, value, amount: preview.amount }, money);
    setBusy(true);
    setError(null);
    try {
      // Direct call, never the outbox: an approval can't be replayed later.
      const order = await withManagerApproval(
        approval.action,
        (headers) =>
          api<Order>(`/orders/lines/${line.id}/discount/`, {
            method: "POST",
            body,
            headers: { ...headers, [IDEMPOTENCY_HEADER]: idemKey },
          }),
        {
          objectType: approval.objectType,
          objectId: approval.objectId,
          amount: approval.amount,
          amountUnit: approval.amountUnit,
          title: type === "nc" ? "Manager approval: Complimentary" : "Manager approval: Item discount",
          description: [`${qty}× ${fullName}`, label, body.reason].filter(Boolean).join(" · "),
        },
      );
      keyRef.current = null;
      onDone(
        order,
        type === "none"
          ? `Removed the ${current.type === "nc" ? "complimentary" : "discount"} on ${fullName}`
          : type === "nc"
            ? `${fullName} is complimentary`
            : `${label} on ${fullName}`,
      );
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const tabs: ReadonlyArray<{ id: LineDiscountKind; short: string; long: string }> = [
    { id: "nc", short: "NC", long: "Complimentary" },
    { id: "percent", short: "%", long: "Percent off" },
    { id: "fixed", short: symbol, long: "Amount off" },
  ];

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel ld-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={subId}
        aria-busy={busy || undefined}
        tabIndex={-1}
      >
        <h2 id={titleId} className="ld-title">
          Discount / NC
        </h2>
        <p id={subId} className="muted ld-sub">
          {qty}× {fullName} · {money(gross)}
        </p>
        {hasCurrent ? (
          <p className="ld-current">
            <span className={`ticket-line-adj${current.type === "nc" ? " is-nc" : ""}`}>
              {lineDiscountLabel(current, money)}
            </span>
            {current.reason ? <span className="ld-current__reason">{current.reason}</span> : null}
          </p>
        ) : null}

        {!online ? (
          <div className="tm-offline" role="status">
            {LINE_DISCOUNT_OFFLINE_MESSAGE}
          </div>
        ) : null}

        <div className="ld-tabs" role="group" aria-label="Adjustment type">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              className={`pay-chip ld-tab${kind === t.id ? " is-active" : ""}`}
              aria-pressed={kind === t.id}
              disabled={busy}
              onClick={() => pickKind(t.id)}
            >
              <span className="ld-tab__short">{t.short}</span>{" "}
              <span className="ld-tab__long">{t.long}</span>
            </button>
          ))}
        </div>

        {kind === "nc" ? (
          <p className="muted ld-note">The whole line is free: no charge and no GST. Stock is still used.</p>
        ) : (
          <div className="ld-value">
            <label htmlFor={valueId} className="ld-label">
              {kind === "percent" ? "Percent off" : `Amount off the line (${symbol})`}
            </label>
            <div className="ld-value-row">
              {kind === "fixed" ? (
                <span className="ld-affix" aria-hidden="true">
                  {symbol}
                </span>
              ) : null}
              <input
                id={valueId}
                className="ld-input"
                inputMode="decimal"
                autoComplete="off"
                placeholder={kind === "percent" ? "10" : "20"}
                value={value}
                disabled={busy}
                aria-describedby={hint && !error ? hintId : undefined}
                onChange={(e) => setValue(sanitizeDiscountInput(e.target.value))}
              />
              {kind === "percent" ? (
                <span className="ld-affix" aria-hidden="true">
                  %
                </span>
              ) : null}
            </div>
            <div className="ld-quick" role="group" aria-label="Quick values">
              {(kind === "percent" ? PERCENT_PRESETS : amountPresets).map((v) => (
                <button
                  key={v}
                  type="button"
                  className="qty-chip ld-quick__chip"
                  aria-pressed={moneyUnits(value) === moneyUnits(v) && value !== ""}
                  disabled={busy}
                  onClick={() => setValue(v)}
                >
                  {kind === "percent" ? `${v} %` : money(v)}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="ld-reason">
          <span className="ld-label" id={`${reasonId}-presets`}>
            Reason
          </span>
          <div className="disc-reason-chips" role="group" aria-labelledby={`${reasonId}-presets`}>
            {reasons.map((r) => (
              <button
                key={r}
                type="button"
                className="disc-reason-chip"
                aria-pressed={reason === r}
                disabled={busy}
                onClick={() => setReason(r)}
              >
                {r}
              </button>
            ))}
          </div>
          <label htmlFor={reasonId} className="sr-only">
            Reason (at least 3 characters)
          </label>
          <input
            id={reasonId}
            className="ld-input ld-input--reason"
            placeholder="Or type a reason"
            value={reason}
            maxLength={255}
            disabled={busy}
            onChange={(e) => setReason(e.target.value)}
          />
        </div>

        <p className="ld-preview" aria-live="polite">
          <span>Line amount</span>
          <span className="ld-preview__amounts">
            {moneyUnits(preview.amount) > 0 ? (
              <s className="ld-preview__gross">
                <span className="sr-only">was </span>
                {money(gross)}
              </s>
            ) : null}
            <strong>
              {moneyUnits(preview.amount) > 0 ? <span className="sr-only">now </span> : null}
              {money(preview.net)}
            </strong>
          </span>
        </p>
        {capped ? <p className="muted ld-note">Capped at the line value ({money(gross)}).</p> : null}

        {error ? (
          <div className="add-sheet-error" role="alert">
            {error}
          </div>
        ) : null}
        {hint && !error ? (
          <p id={hintId} className="add-sheet-reason ld-hint" role="status">
            {hint}
          </p>
        ) : null}

        <div className="ld-actions">
          {hasCurrent ? (
            <button
              type="button"
              className="btn btn-danger"
              disabled={busy || !online}
              onClick={() => void send("none")}
            >
              Remove
            </button>
          ) : null}
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || !online || !!invalid || unchanged}
            aria-describedby={hint && !error ? hintId : undefined}
            onClick={() => void send(kind)}
            data-dialog-primary
          >
            {busy ? "Saving…" : kind === "nc" ? "Make complimentary" : "Apply discount"}
          </button>
        </div>
      </div>
    </div>
  );
}

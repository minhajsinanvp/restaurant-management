"use client";

/**
 * One plain audit row (docs/v2/types/audit.md § Plain rows), shared by Admin → Audit log and
 * Superadmin → Activity (design C, docs/v2/design/activity-log-designs.html): time · shop tag ·
 * kind chip · **who** + sentence · "● needs a look" · money on the right with before → after
 * under it. Click / Enter opens the details; Superadmin also gets a closed "Technical details".
 * Styles: styles/activity.css (imported by each page).
 */

import { Fragment } from "react";

import {
  canFilterByWho,
  detailMoneyDelta,
  formatSignedMoney,
  isShopLogOff,
  kindChipClass,
  kindLabel,
  moneyBeforeAfter,
  moneyTone,
  pageCount,
  pagingText,
  rowDay,
  rowTime,
  splitMoneyTokens,
  whoActivityLabel,
  type ActivityShop,
  type AuditPlainRow,
  type AuditTechnical,
} from "@/lib/admin/auditRows";

/** Server text with `{m:}` tokens in the shop's currency; money bold where asked (details). */
export function TokenText({
  text,
  currency,
  boldMoney = false,
}: {
  text: string;
  currency: string;
  boldMoney?: boolean;
}) {
  return (
    <>
      {splitMoneyTokens(text, currency).map((p, i) =>
        p.type === "money" && boldMoney ? (
          <b key={i} className="act-amt">
            {p.text}
          </b>
        ) : (
          <Fragment key={i}>{p.text}</Fragment>
        ),
      )}
    </>
  );
}

/** "**Shabeer** removed 1× … from Table 4's bill · Wrong item · OK'd by Siju". */
export function AuditSentence({ row, currency }: { row: AuditPlainRow; currency: string }) {
  return (
    <>
      {row.who ? (
        <>
          <b className="act-who">{row.who}</b>{" "}
        </>
      ) : null}
      <TokenText text={row.text} currency={currency} />
      {row.note ? (
        <>
          {" · "}
          <TokenText text={row.note} currency={currency} />
        </>
      ) : null}
    </>
  );
}

function rowWhen(iso: string, timeZone: string | undefined, showDay: boolean): string {
  const time = rowTime(iso, timeZone);
  return showDay ? `${rowDay(iso, timeZone)}, ${time}` : time;
}

function TechnicalDetails({ technical }: { technical: AuditTechnical }) {
  const object = [technical.object_type, technical.object_id].filter(Boolean).join(" ");
  return (
    <details className="act-tech">
      <summary>Technical details</summary>
      <dl className="act-tech-ids">
        <dt>Action</dt>
        <dd>{technical.action || "—"}</dd>
        <dt>Object</dt>
        <dd>{object || "—"}</dd>
        <dt>Request</dt>
        <dd>{technical.request_id || "—"}</dd>
      </dl>
      <pre className="act-json">{JSON.stringify(technical.payload ?? {}, null, 2)}</pre>
    </details>
  );
}

export type AuditRowProps = {
  row: AuditPlainRow;
  /** The shop's currency_code (Superadmin: the row's shop). */
  currency: string;
  /** Shop page: omit (the shop's own timezone). */
  timeZone?: string;
  /** Dates cover more than one day: show the day under the time. */
  showDay: boolean;
  open: boolean;
  onToggle: (id: string) => void;
  /** Superadmin only: the shop tag (+ "log off" when the shop's Audit log is off). */
  shop?: ActivityShop | null;
  /** Superadmin only: action, ids and payload in a closed "Technical details". */
  technical?: AuditTechnical | null;
  /** "<who>'s activity": filter the list to this person. */
  onWhoActivity?: (row: AuditPlainRow) => void;
};

export function AuditRow({
  row,
  currency,
  timeZone,
  showDay,
  open,
  onToggle,
  shop,
  technical,
  onWhoActivity,
}: AuditRowProps) {
  const openId = `act-open-${row.id}`;
  const tone = row.money ? moneyTone(row.money.delta) : "zero";
  const beforeAfter = moneyBeforeAfter(row.money, currency);
  const details = Array.isArray(row.details) ? row.details : [];
  const canWho = !!onWhoActivity && canFilterByWho(row);

  return (
    <li className={`act-row${open ? " is-open" : ""}`}>
      <button
        type="button"
        className="act-row-toggle"
        aria-expanded={open}
        aria-controls={open ? openId : undefined}
        onClick={() => onToggle(row.id)}
      >
        <span className="act-t">
          {rowTime(row.created_at, timeZone)}
          {showDay ? <small>{rowDay(row.created_at, timeZone)}</small> : null}
        </span>
        <span className="act-what">
          {shop ? (
            <>
              <span className="act-shop">{shop.name}</span>{" "}
            </>
          ) : null}
          {isShopLogOff(shop) ? (
            <>
              <span className="act-logoff" title="This shop's Audit log is off; only MeelMate sees these rows">
                log off
              </span>{" "}
            </>
          ) : null}
          <span className={kindChipClass(row.kind)}>{row.label || kindLabel(row.kind)}</span>{" "}
          <AuditSentence row={row} currency={currency} />
          {row.needs_look ? (
            <span className="act-flag" title={row.needs_look}>
              <span aria-hidden="true">{"● "}</span>needs a look
            </span>
          ) : null}
        </span>
        <span className={`act-money is-${tone}`}>
          {row.money ? formatSignedMoney(row.money.delta, currency) : null}
          {beforeAfter ? <small>{beforeAfter}</small> : null}
        </span>
      </button>
      {open ? (
        <div id={openId} className="act-open">
          {row.needs_look ? <p className="act-open-why">Needs a look: {row.needs_look}</p> : null}
          {details.length ? (
            <dl className="act-detail">
              {details.map((d, i) => {
                const delta = detailMoneyDelta(d, row.money);
                return (
                  <Fragment key={`${d.label}-${i}`}>
                    <dt>{d.label}</dt>
                    <dd>
                      <TokenText text={d.value} currency={currency} boldMoney />
                      {delta ? (
                        <>
                          {" "}
                          <span className={`act-delta is-${moneyTone(delta)}`}>
                            {formatSignedMoney(delta, currency)}
                          </span>
                        </>
                      ) : null}
                    </dd>
                  </Fragment>
                );
              })}
            </dl>
          ) : (
            <p className="act-open-none">No more details for this entry.</p>
          )}
          {canWho ? (
            <div className="act-links">
              <button type="button" className="act-btn" onClick={() => onWhoActivity?.(row)}>
                {whoActivityLabel(row.who)}
              </button>
            </div>
          ) : null}
          {technical ? <TechnicalDetails technical={technical} /> : null}
        </div>
      ) : null}
    </li>
  );
}

/** A "Needs a look" card: reason, sentence, "Shop · 9:30 pm". */
export function NeedsLookCard({
  row,
  currency,
  timeZone,
  showDay,
  shopName,
}: {
  row: AuditPlainRow;
  currency: string;
  timeZone?: string;
  showDay: boolean;
  shopName?: string;
}) {
  const when = rowWhen(row.created_at, timeZone, showDay);
  return (
    <li className="act-alert">
      <span className="act-why">{row.needs_look}</span>
      <span className="act-s">
        <AuditSentence row={row} currency={currency} />
      </span>
      <span className="act-m">{[shopName, when].filter(Boolean).join(" · ")}</span>
    </li>
  );
}

/** Previous / Next with "Page x of y · n entries". */
export function AuditPager({
  page,
  pageSize,
  total,
  disabled,
  onPage,
}: {
  page: number;
  pageSize: number;
  total: number;
  disabled?: boolean;
  onPage: (page: number) => void;
}) {
  if (total <= 0) return null;
  const pages = pageCount(total, pageSize);
  return (
    <nav className="act-pager" aria-label="Pages">
      {pages > 1 ? (
        <button
          type="button"
          className="btn btn-ghost"
          disabled={disabled || page <= 1}
          onClick={() => onPage(page - 1)}
        >
          Previous
        </button>
      ) : null}
      <span className="act-pager-text">{pagingText(Math.min(page, pages), pages, total)}</span>
      {pages > 1 ? (
        <button
          type="button"
          className="btn btn-ghost"
          disabled={disabled || page >= pages}
          onClick={() => onPage(page + 1)}
        >
          Next
        </button>
      ) : null}
    </nav>
  );
}

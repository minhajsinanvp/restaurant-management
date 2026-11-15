"use client";

import "@/styles/date-range.css";

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";

import {
  addDays,
  customRangeText,
  DAY_PRESETS,
  dayLabel,
  isoDate,
  matchPreset,
  monthTitle,
  monthWeeks,
  orderedRange,
  parseIsoDate,
  RANGE_PRESETS,
  rangeLabel,
  type DateRange,
  type DayPresetKey,
  type RangePresetKey,
} from "@/lib/dateRange";

const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
const DEFAULT_PRESETS: RangePresetKey[] = [
  "all",
  "today",
  "yesterday",
  "this_week",
  "last_week",
  "last_7",
  "this_month",
  "last_month",
  "last_30",
];

/**
 * Date range filter: one button ("Today", "12–18 Oct 2026", "All dates") opening quick ranges
 * and a two-month calendar for a custom range (tap the first day, then the last, Apply).
 * A quick range applies at once. Future days can't be picked.
 */
export function DateRangePicker({
  value,
  onChange,
  presets = DEFAULT_PRESETS,
  labelledBy,
  ariaLabel,
  disabled,
  getToday,
}: {
  value: DateRange;
  onChange: (range: DateRange) => void;
  presets?: readonly RangePresetKey[];
  /** id of the visible field label, for screen readers (or `ariaLabel` when there is none). */
  labelledBy?: string;
  ariaLabel?: string;
  disabled?: boolean;
  /** What "today" is (default the device's date). Sales pages pass `businessTodayDate`
   *  (business-day.md): at 00:30 "Today" is still last night. */
  getToday?: () => Date;
}) {
  const pop = usePopover();
  const [draft, setDraft] = useState<DateRange>(value);
  const [hover, setHover] = useState<string | null>(null);
  const [view, setView] = useState(() => monthStart(getToday ? getToday() : new Date()));

  // "Today" is read when the picker renders, so a counter left open past midnight moves on.
  const today = getToday ? getToday() : new Date();
  const todayIso = isoDate(today);
  const active = matchPreset(value, today, presets);

  function openPicker() {
    setDraft(value);
    setHover(null);
    // The right-hand month shows the range's end (or this month); the left one the month before.
    const end = parseIsoDate(value.to) ?? parseIsoDate(value.from) ?? today;
    setView(monthStart(new Date(end.getFullYear(), end.getMonth() - 1, 1)));
    pop.setOpen(true);
  }

  function pickDay(iso: string) {
    if (!draft.from || draft.to) setDraft({ from: iso, to: "" });
    else setDraft(orderedRange(draft.from, iso));
  }

  // While the second day isn't picked yet, hovering shows the range it would make.
  const shown: DateRange = useMemo(() => {
    if (draft.from && !draft.to && hover) return orderedRange(draft.from, hover);
    return draft;
  }, [draft, hover]);

  const months = [view, shiftMonth(view, 1)];

  return (
    <div className="dr" ref={pop.wrapRef}>
      <Trigger
        pop={pop}
        label={rangeLabel(value, today, presets)}
        labelledBy={labelledBy}
        ariaLabel={ariaLabel}
        disabled={disabled}
        onOpen={openPicker}
      />
      {pop.open ? (
        <div className="dr-pop" id={pop.id} role="dialog" aria-label="Choose dates">
          <ul className="dr-presets" aria-label="Quick ranges">
            {RANGE_PRESETS.filter((p) => presets.includes(p.key)).map((p) => (
              <li key={p.key}>
                <button
                  type="button"
                  className={`dr-preset${active === p.key ? " is-on" : ""}`}
                  aria-pressed={active === p.key}
                  onClick={() => {
                    onChange(p.range(today));
                    pop.close();
                  }}
                >
                  {p.label}
                </button>
              </li>
            ))}
          </ul>

          <div className="dr-custom">
            <MonthNav
              hint="Custom: tap the first day, then the last"
              onPrev={() => setView(shiftMonth(view, -1))}
              onNext={() => setView(shiftMonth(view, 1))}
              nextDisabled={months[1] >= monthStart(today)}
            />
            <div className="dr-months" onPointerLeave={() => setHover(null)}>
              {months.map((m, i) => (
                <MonthGrid
                  key={i}
                  month={m}
                  className={i === 0 ? "dr-month--prev" : undefined}
                  todayIso={todayIso}
                  isDisabled={(iso) => iso > todayIso}
                  dayClass={(iso) => {
                    const start = iso === shown.from;
                    const end = iso === (shown.to || shown.from);
                    const inRange = !!shown.from && !!shown.to && iso > shown.from && iso < shown.to;
                    return [start ? "is-start" : "", end ? "is-end" : "", inRange ? "in-range" : ""].join(" ");
                  }}
                  onHover={setHover}
                  onPick={pickDay}
                />
              ))}
            </div>
            <div className="dr-foot">
              <span className="dr-foot__text" aria-live="polite">
                {draft.from ? customRangeText({ from: draft.from, to: draft.to || draft.from }) : "Pick a day"}
              </span>
              <button type="button" className="dr-btn" onClick={() => pop.close()}>
                Cancel
              </button>
              <button
                type="button"
                className="dr-btn dr-btn--primary"
                disabled={!draft.from}
                onClick={() => {
                  onChange({ from: draft.from, to: draft.to || draft.from });
                  pop.close();
                }}
              >
                Apply
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/**
 * One day ("Today", "Yesterday", "Tomorrow", "24 Oct 2026"): quick days and a calendar; a tap on
 * a day applies at once. `allowFuture` for forward dates (reservations, expected deliveries).
 */
export function DatePicker({
  value,
  onChange,
  allowFuture = false,
  quick = allowFuture ? ["today", "tomorrow"] : ["today", "yesterday"],
  placeholder,
  clearable = false,
  labelledBy,
  ariaLabel,
  disabled,
}: {
  value: string;
  onChange: (iso: string) => void;
  allowFuture?: boolean;
  quick?: readonly DayPresetKey[];
  placeholder?: string;
  /** Show "No date" (empty value) — for an optional field. */
  clearable?: boolean;
  labelledBy?: string;
  ariaLabel?: string;
  disabled?: boolean;
}) {
  const pop = usePopover();
  const [view, setView] = useState(() => monthStart(new Date()));
  const today = new Date();
  const todayIso = isoDate(today);

  function openPicker() {
    setView(monthStart(parseIsoDate(value) ?? today));
    pop.setOpen(true);
  }

  function pick(iso: string) {
    onChange(iso);
    pop.close();
  }

  return (
    <div className="dr" ref={pop.wrapRef}>
      <Trigger
        pop={pop}
        label={dayLabel(value, today, placeholder)}
        labelledBy={labelledBy}
        ariaLabel={ariaLabel}
        disabled={disabled}
        onOpen={openPicker}
      />
      {pop.open ? (
        <div className="dr-pop dr-pop--single" id={pop.id} role="dialog" aria-label="Choose a date">
          <ul className="dr-presets" aria-label="Quick days">
            {DAY_PRESETS.filter((p) => quick.includes(p.key)).map((p) => {
              const iso = isoDate(addDays(today, p.offset));
              return (
                <li key={p.key}>
                  <button
                    type="button"
                    className={`dr-preset${value === iso ? " is-on" : ""}`}
                    aria-pressed={value === iso}
                    onClick={() => pick(iso)}
                  >
                    {p.label}
                  </button>
                </li>
              );
            })}
            {clearable ? (
              <li>
                <button type="button" className={`dr-preset${!value ? " is-on" : ""}`} onClick={() => pick("")}>
                  No date
                </button>
              </li>
            ) : null}
          </ul>
          <div className="dr-custom">
            <MonthNav
              onPrev={() => setView(shiftMonth(view, -1))}
              onNext={() => setView(shiftMonth(view, 1))}
              nextDisabled={!allowFuture && view >= monthStart(today)}
            />
            <div className="dr-months dr-months--single">
              <MonthGrid
                month={view}
                todayIso={todayIso}
                isDisabled={(iso) => !allowFuture && iso > todayIso}
                dayClass={(iso) => (iso === value ? "is-start is-end" : "")}
                onPick={pick}
              />
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/* ---- shared pieces ---- */

type Popover = ReturnType<typeof usePopover>;

/** Open / close a pop-up: Esc or a tap outside closes it and puts focus back on the button. */
function usePopover() {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const id = useId();

  function close() {
    setOpen(false);
    triggerRef.current?.focus();
  }

  useEffect(() => {
    if (!open) return;
    function onDown(e: PointerEvent) {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
      }
    }
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return { open, setOpen, close, wrapRef, triggerRef, id };
}

function Trigger({
  pop,
  label,
  labelledBy,
  ariaLabel,
  disabled,
  onOpen,
}: {
  pop: Popover;
  label: string;
  labelledBy?: string;
  ariaLabel?: string;
  disabled?: boolean;
  onOpen: () => void;
}) {
  return (
    <button
      ref={pop.triggerRef}
      type="button"
      className="dr-trigger"
      aria-haspopup="dialog"
      aria-expanded={pop.open}
      aria-controls={pop.open ? pop.id : undefined}
      aria-labelledby={labelledBy ? `${labelledBy} ${pop.id}-label` : undefined}
      aria-label={!labelledBy && ariaLabel ? `${ariaLabel}: ${label}` : undefined}
      disabled={disabled}
      onClick={() => (pop.open ? pop.close() : onOpen())}
    >
      <svg className="dr-icon" viewBox="0 0 24 24" aria-hidden="true">
        <rect x="3" y="5" width="18" height="16" rx="2" />
        <path d="M3 10h18M8 3v4M16 3v4" />
      </svg>
      <span id={`${pop.id}-label`} className="dr-trigger__text">
        {label}
      </span>
      <span aria-hidden="true">▾</span>
    </button>
  );
}

function MonthNav({
  hint,
  onPrev,
  onNext,
  nextDisabled,
}: {
  hint?: ReactNode;
  onPrev: () => void;
  onNext: () => void;
  nextDisabled: boolean;
}) {
  return (
    <div className="dr-nav">
      <button type="button" className="dr-arrow" aria-label="Previous month" onClick={onPrev}>
        ‹
      </button>
      <span className="dr-nav__hint">{hint}</span>
      <button type="button" className="dr-arrow" aria-label="Next month" disabled={nextDisabled} onClick={onNext}>
        ›
      </button>
    </div>
  );
}

function MonthGrid({
  month,
  className,
  todayIso,
  isDisabled,
  dayClass,
  onHover,
  onPick,
}: {
  month: Date;
  className?: string;
  todayIso: string;
  isDisabled: (iso: string) => boolean;
  /** Extra classes for a day: is-start / is-end / in-range. */
  dayClass: (iso: string) => string;
  onHover?: (iso: string) => void;
  onPick: (iso: string) => void;
}) {
  const title = monthTitle(month.getFullYear(), month.getMonth());
  return (
    <div className={`dr-month${className ? ` ${className}` : ""}`}>
      <div className="dr-month__title">{title}</div>
      <div className="dr-grid" role="grid" aria-label={title}>
        {WEEKDAYS.map((w) => (
          <span key={w} className="dr-wd" aria-hidden="true">
            {w}
          </span>
        ))}
        {monthWeeks(month.getFullYear(), month.getMonth())
          .flat()
          .map((d, j) => {
            if (!d) return <span key={`pad-${j}`} />;
            const iso = isoDate(d);
            const extra = dayClass(iso).trim();
            return (
              <button
                key={iso}
                type="button"
                className={["dr-day", extra, iso === todayIso ? "is-today" : ""].filter(Boolean).join(" ")}
                disabled={isDisabled(iso)}
                aria-pressed={extra !== ""}
                aria-label={`${d.getDate()} ${monthTitle(d.getFullYear(), d.getMonth())}${
                  iso === todayIso ? " (today)" : ""
                }`}
                onPointerEnter={onHover ? () => onHover(iso) : undefined}
                onClick={() => onPick(iso)}
              >
                {d.getDate()}
              </button>
            );
          })}
      </div>
    </div>
  );
}

function monthStart(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), 1);
}

function shiftMonth(d: Date, n: number): Date {
  return new Date(d.getFullYear(), d.getMonth() + n, 1);
}

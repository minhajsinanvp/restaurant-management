"use client";

import "@/styles/date-range.css";

import { useEffect, useId, useMemo, useRef, useState } from "react";

import {
  customRangeText,
  isoDate,
  matchPreset,
  monthTitle,
  monthWeeks,
  orderedRange,
  parseIsoDate,
  RANGE_PRESETS,
  rangeLabel,
  type DateRange,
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
  disabled,
}: {
  value: DateRange;
  onChange: (range: DateRange) => void;
  presets?: readonly RangePresetKey[];
  /** id of the visible field label, for screen readers. */
  labelledBy?: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<DateRange>(value);
  const [hover, setHover] = useState<string | null>(null);
  const [view, setView] = useState(() => monthStart(new Date()));
  const wrapRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popId = useId();

  // "Today" is read when the picker renders, so a counter left open past midnight moves on.
  const today = new Date();
  const todayIso = isoDate(today);
  const label = rangeLabel(value, today, presets);
  const active = matchPreset(value, today, presets);

  function openPicker() {
    setDraft(value);
    setHover(null);
    // The right-hand month shows the range's end (or this month); the left one the month before.
    const end = parseIsoDate(value.to) ?? parseIsoDate(value.from) ?? today;
    setView(monthStart(new Date(end.getFullYear(), end.getMonth() - 1, 1)));
    setOpen(true);
  }

  function close(focusTrigger = true) {
    setOpen(false);
    if (focusTrigger) triggerRef.current?.focus();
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

  function pickDay(iso: string) {
    if (!draft.from || draft.to) setDraft({ from: iso, to: "" });
    else setDraft(orderedRange(draft.from, iso));
  }

  // While the second day isn't picked yet, hovering shows the range it would make.
  const shown: DateRange = useMemo(() => {
    if (draft.from && !draft.to && hover) return orderedRange(draft.from, hover);
    return draft;
  }, [draft, hover]);

  const months = [view, monthStart(new Date(view.getFullYear(), view.getMonth() + 1, 1))];

  return (
    <div className="dr" ref={wrapRef}>
      <button
        ref={triggerRef}
        type="button"
        className="dr-trigger"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        aria-labelledby={labelledBy ? `${labelledBy} ${popId}-label` : undefined}
        disabled={disabled}
        onClick={() => (open ? close() : openPicker())}
      >
        <svg className="dr-icon" viewBox="0 0 24 24" aria-hidden="true">
          <rect x="3" y="5" width="18" height="16" rx="2" />
          <path d="M3 10h18M8 3v4M16 3v4" />
        </svg>
        <span id={`${popId}-label`} className="dr-trigger__text">
          {label}
        </span>
        <span aria-hidden="true">▾</span>
      </button>

      {open ? (
        <div className="dr-pop" id={popId} role="dialog" aria-label="Choose dates">
          <ul className="dr-presets" aria-label="Quick ranges">
            {RANGE_PRESETS.filter((p) => presets.includes(p.key)).map((p) => (
              <li key={p.key}>
                <button
                  type="button"
                  className={`dr-preset${active === p.key ? " is-on" : ""}`}
                  aria-pressed={active === p.key}
                  onClick={() => {
                    onChange(p.range(today));
                    close();
                  }}
                >
                  {p.label}
                </button>
              </li>
            ))}
          </ul>

          <div className="dr-custom">
            <div className="dr-nav">
              <button
                type="button"
                className="dr-arrow"
                aria-label="Previous month"
                onClick={() => setView(monthStart(new Date(view.getFullYear(), view.getMonth() - 1, 1)))}
              >
                ‹
              </button>
              <span className="dr-nav__hint">Custom: tap the first day, then the last</span>
              <button
                type="button"
                className="dr-arrow"
                aria-label="Next month"
                disabled={months[1] >= monthStart(today)}
                onClick={() => setView(monthStart(new Date(view.getFullYear(), view.getMonth() + 1, 1)))}
              >
                ›
              </button>
            </div>
            <div className="dr-months" onPointerLeave={() => setHover(null)}>
              {months.map((m, i) => (
                <div key={i} className={`dr-month${i === 0 ? " dr-month--prev" : ""}`}>
                  <div className="dr-month__title">{monthTitle(m.getFullYear(), m.getMonth())}</div>
                  <div className="dr-grid" role="grid" aria-label={monthTitle(m.getFullYear(), m.getMonth())}>
                    {WEEKDAYS.map((w) => (
                      <span key={w} className="dr-wd" aria-hidden="true">
                        {w}
                      </span>
                    ))}
                    {monthWeeks(m.getFullYear(), m.getMonth())
                      .flat()
                      .map((d, j) => {
                        if (!d) return <span key={`pad-${j}`} />;
                        const iso = isoDate(d);
                        const future = iso > todayIso;
                        const start = iso === shown.from;
                        const end = iso === (shown.to || shown.from);
                        const inRange = !!shown.from && !!shown.to && iso > shown.from && iso < shown.to;
                        return (
                          <button
                            key={iso}
                            type="button"
                            className={[
                              "dr-day",
                              start ? "is-start" : "",
                              end ? "is-end" : "",
                              inRange ? "in-range" : "",
                              iso === todayIso ? "is-today" : "",
                            ]
                              .filter(Boolean)
                              .join(" ")}
                            disabled={future}
                            aria-pressed={start || end || inRange}
                            aria-label={`${d.getDate()} ${monthTitle(d.getFullYear(), d.getMonth())}${
                              iso === todayIso ? " (today)" : ""
                            }`}
                            onPointerEnter={() => setHover(iso)}
                            onClick={() => pickDay(iso)}
                          >
                            {d.getDate()}
                          </button>
                        );
                      })}
                  </div>
                </div>
              ))}
            </div>
            <div className="dr-foot">
              <span className="dr-foot__text" aria-live="polite">
                {draft.from ? customRangeText({ from: draft.from, to: draft.to || draft.from }) : "Pick a day"}
              </span>
              <button type="button" className="dr-btn" onClick={() => close()}>
                Cancel
              </button>
              <button
                type="button"
                className="dr-btn dr-btn--primary"
                disabled={!draft.from}
                onClick={() => {
                  onChange({ from: draft.from, to: draft.to || draft.from });
                  close();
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

function monthStart(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), 1);
}

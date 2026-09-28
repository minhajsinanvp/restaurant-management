/** Display datetimes in 12-hour clock everywhere in the UI. */

const TIME_12H: Intl.DateTimeFormatOptions = {
  hour: "numeric",
  minute: "2-digit",
  hour12: true,
};

const DATETIME_12H: Intl.DateTimeFormatOptions = {
  year: "numeric",
  month: "short",
  day: "numeric",
  ...TIME_12H,
};

function with12h(options: Intl.DateTimeFormatOptions): Intl.DateTimeFormatOptions {
  const next: Intl.DateTimeFormatOptions = { ...options, hour12: true };
  // Drop keys set to undefined so they don't keep defaults from a prior merge.
  for (const key of Object.keys(next) as (keyof Intl.DateTimeFormatOptions)[]) {
    if (next[key] === undefined) delete next[key];
  }
  return next;
}

export function formatDateTime(
  iso: string | null | undefined,
  fallback = "—",
  options?: Intl.DateTimeFormatOptions,
): string {
  if (!iso) return fallback;
  try {
    return new Date(iso).toLocaleString(
      undefined,
      with12h({ ...DATETIME_12H, ...options }),
    );
  } catch {
    return iso;
  }
}

export function formatTime(
  iso: string | null | undefined,
  fallback = "—",
  options?: Intl.DateTimeFormatOptions,
): string {
  if (!iso) return fallback;
  try {
    return new Date(iso).toLocaleTimeString(
      undefined,
      with12h({ ...TIME_12H, ...options }),
    );
  } catch {
    return iso;
  }
}

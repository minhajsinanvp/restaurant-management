/** business-day.md: the hours a shop's business day may end at (0 = midnight .. 8 am). */
export const DAY_END_HOURS = [0, 1, 2, 3, 4, 5, 6, 7, 8] as const;

/** "12 am (midnight)", "3 am", "5 am (default)". */
export function dayEndLabel(hour: number): string {
  if (hour === 0) return "12 am (midnight)";
  return `${hour} am${hour === 5 ? " (default)" : ""}`;
}

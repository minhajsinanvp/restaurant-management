/**
 * Who took an order / bill and who recorded a payment (docs/v2/types/staff-sales.md).
 *
 * The fields that carry a `StaffRef` (`Order.taken_by`, `Invoice.taken_by`,
 * `Payment.received_by`) are optional on every read type: an older API leaves them out,
 * and the UI then hides the new bits. `null` means "not recorded" (made before the change,
 * or the user was deleted).
 */

/** `StaffRef { id, username, role }`. `role` is a `UserRole` (lib/roles.ts), kept as a string. */
export type StaffRef = { id: string; username: string; role: string };

/** Label for activity with no recorded person (`taken_by` / `received_by` is null). */
export const NOT_RECORDED_LABEL = "Not recorded";

/** The person's username, or null when the ref is missing, null or blank. */
export function staffRefName(ref: StaffRef | null | undefined): string | null {
  const name = ref?.username?.trim();
  return name ? name : null;
}

/** "Waiter: anu", or null when nobody is recorded (show nothing). */
export function waiterLabel(ref: StaffRef | null | undefined): string | null {
  const name = staffRefName(ref);
  return name ? `Waiter: ${name}` : null;
}

/**
 * True when the API sent `taken_by` on any of these objects, even as null. False on an
 * older API that doesn't record staff: callers hide waiter filters and switches then.
 */
export function anyHasTakenBy(rows: readonly { taken_by?: StaffRef | null }[]): boolean {
  return rows.some((r) => r.taken_by !== undefined);
}

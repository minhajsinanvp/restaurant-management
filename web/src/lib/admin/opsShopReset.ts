/** Superadmin → shop → Reset for go-live (docs/v2/types/ops-admin.md § Reset a shop for go-live). */

export type OpsResetGroup = {
  key: string;
  label: string;
  /** Preview: rows a reset would delete now. Result: rows it deleted. */
  count: number;
};

export type OpsResetBlocked = "shop_not_trial";

export type OpsResetPreview = {
  blocked: OpsResetBlocked | null;
  groups: OpsResetGroup[];
  /** Logins other than the owner(s) and MeelMate staff. */
  staff_logins: number;
  /** The next bill number the shop would print now; null before its first bill. */
  next_bill_no: number | null;
};

export type OpsResetResult = {
  groups: OpsResetGroup[];
  staff_removed: number;
  stock_items_zeroed: number;
  tables_freed: number;
};

export const RESET_BLOCKED_TEXT: Record<OpsResetBlocked, string> = {
  shop_not_trial:
    "Only a trial shop can be reset. A live or expired shop's bills are GST records and must be kept.",
};

/** "Bills 40 · Orders 34": groups that have rows, in the server's order. */
export function resetGroupsText(groups: readonly OpsResetGroup[]): string {
  return groups
    .filter((g) => g.count > 0)
    .map((g) => `${g.label} ${g.count}`)
    .join(" · ");
}

function staffText(n: number): string {
  return n === 1 ? "1 staff login" : `${n} staff logins`;
}

/** Lines for the confirm dialog: what goes, and the bill number that starts again. */
export function resetPlanLines(preview: OpsResetPreview, removeStaff: boolean): string[] {
  const lines = preview.groups.filter((g) => g.count > 0).map((g) => `${g.label}: ${g.count}`);
  if (removeStaff && preview.staff_logins > 0) {
    lines.push(`${staffText(preview.staff_logins)} (the owner stays)`);
  }
  if (preview.next_bill_no !== null && preview.next_bill_no > 1) {
    lines.push(`Bill number ${preview.next_bill_no} starts again at 1`);
  }
  return lines;
}

/** Why Reset can't run, or null (the server checks the same rules). */
export function resetBlockedReason(preview: OpsResetPreview | null, removeStaff: boolean): string | null {
  if (!preview) return "Loading…";
  if (preview.blocked) return RESET_BLOCKED_TEXT[preview.blocked];
  if (resetPlanLines(preview, removeStaff).length === 0) return "Nothing to reset: this shop has no bills or activity yet.";
  return null;
}

/** "Deleted: Bills 40 · Orders 34 · 1 staff login. Bill numbers start at 1." */
export function resetDoneText(result: OpsResetResult): string {
  const parts = [resetGroupsText(result.groups)].filter(Boolean);
  if (result.staff_removed > 0) parts.push(staffText(result.staff_removed));
  const what = parts.length ? parts.join(" · ") : "nothing left to delete";
  return `Reset done. Deleted: ${what}. Bill numbers start again at 1.`;
}

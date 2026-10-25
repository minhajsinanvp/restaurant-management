/**
 * Request body for `POST /auth/manager-approval/` — binds the token to a target object and
 * an approved ceiling (docs/v2/types/manager-approval.md). Kept free of React so it is
 * unit-testable; `lib/managerApproval.ts` re-exports it.
 */
export type ApprovalBindingInput = {
  objectType?: string;
  objectId?: string;
  amount?: string | number;
  amountUnit?: "money" | "percent";
};

/** Blank binding fields are left out; `amount` is sent with 2 decimals plus its unit. */
export function approvalRequestBody(
  action: string,
  pin: string,
  binding?: ApprovalBindingInput,
): Record<string, string> {
  const body: Record<string, string> = { pin, action };
  if (binding?.objectId) {
    body.object_id = String(binding.objectId);
    if (binding.objectType) body.object_type = binding.objectType;
  }
  if (binding?.amount !== undefined && binding.amount !== null && String(binding.amount).trim() !== "") {
    const n = Number(binding.amount);
    body.amount = Number.isFinite(n) ? n.toFixed(2) : String(binding.amount);
    body.amount_unit = binding.amountUnit || "money";
  }
  return body;
}

/**
 * What to ask the manager for after a 403 `manager_approval_required`: the server names the
 * action it needs in `error.details.action` (manager-approval.md § Use it). When that is the
 * asked action, or missing (older API), keep the call site's binding. When it is another one
 * (one save can need a different approval, e.g. a lower service charge instead of a discount),
 * ask for that one bound to the same object only — an amount belongs to the asked action.
 */
export function approvalForRetry(
  action: string,
  binding: ApprovalBindingInput | undefined,
  details: unknown,
): { action: string; binding: ApprovalBindingInput | undefined; switched: boolean } {
  const named =
    details && typeof details === "object" && typeof (details as { action?: unknown }).action === "string"
      ? ((details as { action: string }).action || "").trim()
      : "";
  if (!named || named === action) return { action, binding, switched: false };
  return {
    action: named,
    binding: binding?.objectId ? { objectType: binding.objectType, objectId: binding.objectId } : undefined,
    switched: true,
  };
}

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

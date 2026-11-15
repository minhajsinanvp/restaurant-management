/**
 * Admin › Staff people with or without a login (docs/v2/types/staff.md § Staff with no login):
 * the StaffUser shape, the name shown on cards, and the form rules the server also checks.
 */

export type StaffUser = {
  id: string;
  username: string;
  email: string;
  role: string;
  is_active: boolean;
  date_joined: string;
  has_manager_pin?: boolean;
  full_name?: string;
  phone?: string;
  job_title?: string;
  /** Missing on an older API = has a login. */
  can_sign_in?: boolean;
  display_name?: string;
};

/** Suggestions for the Job box (free text; the server takes any 0..40 letters). */
export const JOB_SUGGESTIONS = ["Cook", "Cleaner", "Helper", "Driver", "Waiter"] as const;

export const FULL_NAME_MIN = 2;
export const FULL_NAME_MAX = 80;
export const PHONE_MAX = 20;
export const JOB_MAX = 40;
export const PASSWORD_MIN = 8;

/** Signs in with a password (older APIs send no flag: everyone did). */
export function canSignIn(u: Pick<StaffUser, "can_sign_in">): boolean {
  return u.can_sign_in !== false;
}

/** Card / heading name: display_name, else full name, else sign-in name. */
export function staffDisplayName(
  u:
    | { display_name?: string; full_name?: string; username?: string; email?: string }
    | null
    | undefined,
): string {
  return (
    u?.display_name?.trim() || u?.full_name?.trim() || u?.username || u?.email || "—"
  );
}

/** Name box: required (2..80) for a person with no login, optional otherwise. */
export function fullNameProblem(raw: string, required: boolean): string | null {
  const v = raw.trim();
  if (!v) return required ? "Write the name." : null;
  if (v.length < FULL_NAME_MIN) return `Name: at least ${FULL_NAME_MIN} letters.`;
  if (v.length > FULL_NAME_MAX) return `Name: at most ${FULL_NAME_MAX} letters.`;
  return null;
}

/** Phone box: optional; digits, spaces, + and - only, at most 20. */
export function phoneProblem(raw: string): string | null {
  const v = raw.trim();
  if (!v) return null;
  if (!/^[\d\s+-]+$/.test(v)) return "Phone: numbers, spaces, + and - only.";
  if (v.length > PHONE_MAX) return `Phone: at most ${PHONE_MAX} characters.`;
  return null;
}

export function jobProblem(raw: string): string | null {
  return raw.trim().length > JOB_MAX ? `Job: at most ${JOB_MAX} letters.` : null;
}

export type NewStaffForm = {
  canSignIn: boolean;
  fullName: string;
  phone: string;
  job: string;
  username: string;
  password: string;
  role: string;
};

/** First problem of the Add staff form, or null. */
export function newStaffProblem(f: NewStaffForm): string | null {
  const p = fullNameProblem(f.fullName, !f.canSignIn) ?? phoneProblem(f.phone) ?? jobProblem(f.job);
  if (p) return p;
  if (!f.canSignIn) return null;
  if (!f.username.trim()) return "Write the sign-in name.";
  if (f.password.length < PASSWORD_MIN) return `Password: at least ${PASSWORD_MIN} characters.`;
  return null;
}

/** The body for `POST /staff/`: no username / password / role for a person with no login. */
export function newStaffBody(f: NewStaffForm): Record<string, unknown> {
  const extra: Record<string, string> = {};
  if (f.fullName.trim()) extra.full_name = f.fullName.trim();
  if (f.phone.trim()) extra.phone = f.phone.trim();
  if (f.job.trim()) extra.job_title = f.job.trim();
  if (!f.canSignIn) return { can_sign_in: false, ...extra };
  return { username: f.username.trim(), password: f.password, role: f.role, ...extra };
}

/** Changed fields only for `PATCH /staff/<id>/` (username / role only for login people). */
export function editStaffBody(
  u: StaffUser,
  f: { fullName: string; phone: string; job: string; username: string; role: string },
): Record<string, string> {
  const body: Record<string, string> = {};
  if (f.fullName.trim() !== (u.full_name ?? "").trim()) body.full_name = f.fullName.trim();
  if (f.phone.trim() !== (u.phone ?? "").trim()) body.phone = f.phone.trim();
  if (f.job.trim() !== (u.job_title ?? "").trim()) body.job_title = f.job.trim();
  if (canSignIn(u)) {
    if (f.username.trim() && f.username.trim() !== u.username) body.username = f.username.trim();
    if (f.role && f.role !== u.role) body.role = f.role;
  }
  return body;
}

/** Card second line: the job for a no-login person, else "Cashier · Cook"-style role + job. */
export function staffSubtitle(u: StaffUser): string {
  const job = u.job_title?.trim() ?? "";
  if (!canSignIn(u)) return job || "Staff";
  return job ? `${u.role} · ${job}` : u.role;
}

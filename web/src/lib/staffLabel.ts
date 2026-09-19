export function staffLabel(user: { username?: string; email?: string } | null | undefined) {
  return user?.username || user?.email || "—";
}

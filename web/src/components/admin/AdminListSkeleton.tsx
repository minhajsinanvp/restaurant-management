/**
 * Grey placeholder rows where a list will appear, while its first answer loads. The page's
 * heading, filters and buttons stay on screen; only the list area waits (no "No … yet" flash).
 */
export function AdminListSkeleton({
  rows = 4,
  label = "Loading…",
}: {
  rows?: number;
  label?: string;
}) {
  return (
    <div className="admin-list-skeleton" role="status" aria-live="polite">
      <span className="admin-list-skeleton-label">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <span key={i} className="admin-list-skeleton-row" aria-hidden="true" />
      ))}
    </div>
  );
}

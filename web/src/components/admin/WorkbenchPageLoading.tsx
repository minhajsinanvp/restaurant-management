/** Content-area placeholder while the next admin page loads (header + sidebar stay put). */
export function WorkbenchPageLoading() {
  return (
    <div className="admin-page-loading" role="status" aria-live="polite">
      <span className="admin-page-loading-label">Loading…</span>
      <span className="admin-page-loading-bar is-wide" aria-hidden="true" />
      <span className="admin-page-loading-bar" aria-hidden="true" />
      <span className="admin-page-loading-bar" aria-hidden="true" />
      <span className="admin-page-loading-bar is-short" aria-hidden="true" />
    </div>
  );
}

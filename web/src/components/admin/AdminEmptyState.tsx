"use client";

import { AdminAction } from "./AdminAction";
import { AdminIcon, type AdminIconName } from "./AdminIcon";

type AdminEmptyStateProps = {
  icon: AdminIconName;
  title: string;
  description: string;
  /** Primary CTA — use “Add …” wording so empty → create feels intentional. */
  actionLabel?: string;
  onAction?: () => void;
  /** Scrolls/focuses this form panel when Add is clicked (split layouts). */
  formId?: string;
};

function focusAddForm(formId: string) {
  const root = document.getElementById(formId);
  if (!root) return;
  root.scrollIntoView({ behavior: "smooth", block: "nearest" });
  const field = root.querySelector<HTMLElement>(
    "input:not([type='hidden']):not([disabled]), select:not([disabled]), textarea:not([disabled])",
  );
  field?.focus();
}

export function AdminEmptyState({
  icon,
  title,
  description,
  actionLabel,
  onAction,
  formId,
}: AdminEmptyStateProps) {
  const canAct = Boolean(actionLabel && (onAction || formId));

  function handleAdd() {
    if (onAction) {
      onAction();
      return;
    }
    if (formId) focusAddForm(formId);
  }

  return (
    <div className="admin-empty-state">
      <div className="admin-empty-illustration" aria-hidden="true">
        <span className="admin-empty-blob" />
        <span className="admin-empty-blob admin-empty-blob--soft" />
        <span className="admin-empty-icon-wrap">
          <AdminIcon name={icon} />
        </span>
      </div>
      <h3 className="admin-empty-title">{title}</h3>
      <p className="admin-empty-copy">{description}</p>
      {canAct ? (
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="plus"
          label={actionLabel!}
          showLabel
          onClick={handleAdd}
        />
      ) : null}
    </div>
  );
}

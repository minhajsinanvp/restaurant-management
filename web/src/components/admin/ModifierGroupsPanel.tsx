"use client";

import { useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { ModifierGroupDrawer } from "@/components/admin/ModifierGroupDrawer";
import { ApiError } from "@/lib/admin/api";
import {
  activeOptions,
  deactivateModifierGroup,
  optionLabel,
  updateModifierGroup,
} from "@/lib/admin/modifierGroups";
import type { ModifierGroup } from "@/lib/admin/types";
import { formatCurrency } from "@/lib/money";
import { groupRuleLabel } from "@/lib/pos/modifiers";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

/**
 * Admin → Menu → Modifiers (modifiers.md § Admin UI): every group with its rule and priced
 * options; create, edit, remove (soft) and restore. Items pick groups in the item drawer.
 */
export function ModifierGroupsPanel({
  groups,
  loadError,
  currency,
  canEdit,
  onReload,
  onChanged,
}: {
  /** All groups incl. inactive; null while loading. */
  groups: ModifierGroup[] | null;
  loadError: string | null;
  currency: string;
  canEdit: boolean;
  onReload: () => void;
  /** Reload groups and menu items after a write (item payloads embed active groups). */
  onChanged: () => Promise<void>;
}) {
  const { confirm, dialog } = useConfirmDialog();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const money = (v: string) => formatCurrency(v, currency);

  const list = groups ?? [];
  const ordered = [...list.filter((g) => g.is_active), ...list.filter((g) => !g.is_active)];
  const editing = editingId ? list.find((g) => g.id === editingId) ?? null : null;
  const drawerOpen = creating || Boolean(editing);

  async function run(action: () => Promise<unknown>, fallback: string) {
    setBusy(true);
    setError(null);
    try {
      await action();
      await onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : fallback);
    } finally {
      setBusy(false);
    }
  }

  async function removeGroup(g: ModifierGroup) {
    const ok = await confirm({
      title: `Remove “${g.name}”?`,
      body: "The POS stops asking for it. Items keep the link, so restoring brings it back.",
      confirmLabel: "Remove group",
      danger: true,
    });
    if (ok) await run(() => deactivateModifierGroup(g.id), "Could not remove the group");
  }

  function openCreate() {
    setEditingId(null);
    setCreating(true);
  }

  function closeDrawer() {
    setCreating(false);
    setEditingId(null);
  }

  return (
    <section className="panel admin-menu-modifiers" aria-labelledby="admin-modifiers-head">
      {dialog}
      <div className="admin-panel-head">
        <h2 id="admin-modifiers-head">Modifiers</h2>
        {list.length > 0 && canEdit ? (
          <AdminAction
            className="btn btn-primary"
            icon="plus"
            label="Add group"
            showLabel
            disabled={busy}
            onClick={openCreate}
          />
        ) : null}
        <p className="muted">
          Choices the cashier picks when adding a dish: spice level, add-ons, “no onion”. Priced
          options add to the item price, and every pick prints on the KOT. Choose which groups
          each dish asks for in Items → Edit.
        </p>
      </div>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {loadError && !groups ? (
        <div className="error" role="alert">
          {loadError}{" "}
          <button type="button" className="btn btn-ghost" onClick={onReload}>
            Retry
          </button>
        </div>
      ) : !groups ? (
        <p className="muted">Loading modifier groups…</p>
      ) : list.length === 0 ? (
        <AdminEmptyState
          icon="variants"
          title="No modifier groups yet"
          description="Add “Spice level” (required, pick 1) or “Add-ons” (optional, priced) and link them to dishes."
          actionLabel={canEdit ? "Add group" : undefined}
          onAction={canEdit ? openCreate : undefined}
        />
      ) : (
        <div className="admin-card-grid admin-modifier-grid" role="list" aria-label="Modifier groups">
          {ordered.map((g) => {
            const opts = activeOptions(g);
            const hiddenCount = g.options.length - opts.length;
            const required = g.min_select > 0;
            return (
              <article
                key={g.id}
                role="listitem"
                className={`admin-entity-card${editingId === g.id ? " is-editing" : ""}`}
                data-status={g.is_active ? undefined : "off"}
              >
                <div className="admin-entity-card-top">
                  <strong className="admin-entity-card-title">{g.name}</strong>
                  <span
                    className="admin-status"
                    data-status={!g.is_active ? "off" : required ? "reserved" : "active"}
                  >
                    {g.is_active ? (required ? "Required" : "Optional") : "Removed"}
                  </span>
                </div>
                <div className="admin-entity-card-body">
                  <span className="admin-entity-card-subtitle">{groupRuleLabel(g)}</span>
                  {opts.length ? (
                    <ul className="admin-modifier-option-list">
                      {opts.map((o) => (
                        <li key={o.id}>{optionLabel(o, money)}</li>
                      ))}
                    </ul>
                  ) : (
                    <span className="admin-entity-card-note">No options yet — hidden on the POS</span>
                  )}
                  {hiddenCount > 0 ? (
                    <span className="admin-entity-card-meta">
                      {hiddenCount} removed option{hiddenCount === 1 ? "" : "s"}
                    </span>
                  ) : null}
                </div>
                {canEdit ? (
                  <div className="admin-entity-card-actions">
                    <AdminAction
                      className="btn btn-ghost"
                      icon="edit"
                      label={`Edit · ${g.name}`}
                      disabled={busy}
                      onClick={() => {
                        setCreating(false);
                        setEditingId(g.id);
                      }}
                    />
                    {g.is_active ? (
                      <AdminAction
                        className="btn btn-danger"
                        icon="trash"
                        label={`Remove · ${g.name}`}
                        disabled={busy}
                        onClick={() => void removeGroup(g)}
                      />
                    ) : (
                      <AdminAction
                        className="btn btn-ghost"
                        icon="refresh"
                        label={`Restore · ${g.name}`}
                        showLabel
                        disabled={busy}
                        onClick={() =>
                          void run(
                            () => updateModifierGroup(g.id, { is_active: true }),
                            "Could not restore the group",
                          )
                        }
                      />
                    )}
                  </div>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
      {drawerOpen ? (
        <ModifierGroupDrawer
          key={editing?.id ?? "new"}
          open
          group={editing}
          currency={currency}
          canEdit={canEdit}
          nextSortOrder={list.length}
          onClose={closeDrawer}
          onChanged={onChanged}
        />
      ) : null}
    </section>
  );
}

"use client";

import { useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { KitchenNoteDrawer } from "@/components/admin/KitchenNoteDrawer";
import { ApiError } from "@/lib/admin/api";
import {
  KITCHEN_NOTE_LIMITS,
  activeKitchenNoteCount,
  deactivateKitchenNote,
  kitchenNoteScopeLabel,
  nextKitchenNoteSortOrder,
  updateKitchenNote,
} from "@/lib/admin/kitchenNotes";
import type { Category, KitchenNote } from "@/lib/admin/types";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

/**
 * Admin → Menu → Kitchen notes (kitchen-notes.md § Admin UI): every preset with its category
 * scope and sort order; add, edit, remove (soft) and restore. The POS shows them as one-tap
 * chips in the add-item sheet; they print on the KOT and show on the KDS.
 */
export function KitchenNotesPanel({
  notes,
  loadError,
  categories,
  canEdit,
  onReload,
  onChanged,
}: {
  /** All presets incl. removed, ordered (active first); null while loading. */
  notes: KitchenNote[] | null;
  loadError: string | null;
  categories: readonly Category[];
  canEdit: boolean;
  onReload: () => void;
  /** Reload presets after a write. */
  onChanged: () => Promise<void>;
}) {
  const { confirm, dialog } = useConfirmDialog();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const list = notes ?? [];
  const activeCount = activeKitchenNoteCount(notes);
  const atLimit = activeCount >= KITCHEN_NOTE_LIMITS.activePerShop;
  const editing = editingId ? list.find((n) => n.id === editingId) ?? null : null;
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

  async function removeNote(n: KitchenNote) {
    const ok = await confirm({
      title: `Remove “${n.text}”?`,
      body: "The POS stops offering it. Notes already on tickets stay; restoring brings it back.",
      confirmLabel: "Remove note",
      danger: true,
    });
    if (ok) await run(() => deactivateKitchenNote(n.id), "Could not remove the note");
  }

  function restoreNote(n: KitchenNote) {
    if (atLimit) {
      setError(`At most ${KITCHEN_NOTE_LIMITS.activePerShop} active notes per shop — remove one first`);
      return;
    }
    void run(() => updateKitchenNote(n.id, { is_active: true }), "Could not restore the note");
  }

  function openCreate() {
    if (atLimit) {
      setError(`At most ${KITCHEN_NOTE_LIMITS.activePerShop} active notes per shop — remove one first`);
      return;
    }
    setError(null);
    setEditingId(null);
    setCreating(true);
  }

  function closeDrawer() {
    setCreating(false);
    setEditingId(null);
  }

  return (
    <section className="panel admin-menu-kitchen-notes" aria-labelledby="admin-kitchen-notes-head">
      {dialog}
      <div className="admin-panel-head">
        <h2 id="admin-kitchen-notes-head">Kitchen notes</h2>
        {list.length > 0 && canEdit ? (
          <AdminAction
            className="btn btn-primary"
            icon="plus"
            label="Add note"
            showLabel
            disabled={busy}
            onClick={openCreate}
          />
        ) : null}
        <p className="muted">
          One-tap notes the cashier adds to a dish: “Less spicy”, “No onion”, “Parcel”. They print
          on the KOT and show on the KDS, and never change the price. Limit a note to some
          categories (“No ice” on Beverages) or leave it on every item.
          {list.length > 0 ? ` ${activeCount} of ${KITCHEN_NOTE_LIMITS.activePerShop} active.` : ""}
        </p>
      </div>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {loadError && !notes ? (
        <div className="error" role="alert">
          {loadError}{" "}
          <button type="button" className="btn btn-ghost" onClick={onReload}>
            Retry
          </button>
        </div>
      ) : !notes ? (
        <p className="muted" role="status">
          Loading kitchen notes…
        </p>
      ) : list.length === 0 ? (
        <AdminEmptyState
          icon="menu"
          title="No kitchen notes yet"
          description="Add “Less spicy”, “No onion” or “Parcel” so the cashier taps instead of typing."
          actionLabel={canEdit ? "Add note" : undefined}
          onAction={canEdit ? openCreate : undefined}
        />
      ) : (
        <div className="admin-card-grid admin-kitchen-note-grid" role="list" aria-label="Kitchen notes">
          {list.map((n) => (
            <article
              key={n.id}
              role="listitem"
              className={`admin-entity-card${editingId === n.id ? " is-editing" : ""}`}
              data-status={n.is_active ? undefined : "off"}
            >
              <div className="admin-entity-card-top">
                <strong className="admin-entity-card-title">{n.text}</strong>
                <span className="admin-status" data-status={n.is_active ? "active" : "off"}>
                  {n.is_active ? "Active" : "Removed"}
                </span>
              </div>
              <div className="admin-entity-card-body">
                <span className="admin-entity-card-subtitle">{kitchenNoteScopeLabel(n, categories)}</span>
                <span className="admin-entity-card-meta">Sort order {n.sort_order}</span>
              </div>
              {canEdit ? (
                <div className="admin-entity-card-actions">
                  <AdminAction
                    className="btn btn-ghost"
                    icon="edit"
                    label={`Edit · ${n.text}`}
                    disabled={busy}
                    onClick={() => {
                      setError(null);
                      setCreating(false);
                      setEditingId(n.id);
                    }}
                  />
                  {n.is_active ? (
                    <AdminAction
                      className="btn btn-danger"
                      icon="trash"
                      label={`Remove · ${n.text}`}
                      disabled={busy}
                      onClick={() => void removeNote(n)}
                    />
                  ) : (
                    <AdminAction
                      className="btn btn-ghost"
                      icon="refresh"
                      label={`Restore · ${n.text}`}
                      showLabel
                      disabled={busy}
                      onClick={() => restoreNote(n)}
                    />
                  )}
                </div>
              ) : null}
            </article>
          ))}
        </div>
      )}
      {drawerOpen ? (
        <KitchenNoteDrawer
          key={editing?.id ?? "new"}
          note={editing}
          notes={list}
          categories={categories}
          canEdit={canEdit}
          nextSortOrder={nextKitchenNoteSortOrder(notes)}
          onClose={closeDrawer}
          onChanged={onChanged}
        />
      ) : null}
    </section>
  );
}

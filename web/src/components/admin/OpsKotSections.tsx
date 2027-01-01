"use client";

import { useMemo, useState, type FormEvent } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { PrinterTickBox } from "@/components/admin/PrinterTickBox";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";
import { matchMenuItems, type KotSection, type PrinterMap } from "@/lib/printing";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

type Props = {
  shopId: string;
  map: PrinterMap;
  /** Reload the printer map after a change (keeps unsaved ticks on the cards). */
  onChanged: () => Promise<void>;
};

type SectionDraft = {
  id: string | null;
  name: string;
  branch_id: string;
  category_ids: string[];
  item_ids: string[];
};

export const KOT_SECTION_NAME_MAX = 64;

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/**
 * Superadmin → shop → Printers → KOT sections (print-jobs.md § KOT sections): split kitchen
 * tickets by menu category or single item, e.g. juices to a juice counter printer and Tea to the
 * tea counter (an item's own section wins over its category's). A section is ticked on a
 * printer card above.
 */
export function OpsKotSections({ shopId, map, onChanged }: Props) {
  const { confirm, dialog } = useConfirmDialog();
  const [draft, setDraft] = useState<SectionDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [itemQuery, setItemQuery] = useState("");
  const base = `/ops/tenants/${shopId}/kot-sections/`;
  const multiBranch = map.branches.length > 1;
  const defaultBranch = map.branches.find((b) => b.is_default)?.id || map.branches[0]?.id || "";

  const categoryName = useMemo(() => new Map(map.categories.map((c) => [c.id, c.name])), [map.categories]);
  const items = useMemo(() => map.items ?? [], [map.items]);
  const itemById = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);
  const branchName = useMemo(() => new Map(map.branches.map((b) => [b.id, b.name])), [map.branches]);

  /** Saved printers that print a section (from the server, not unsaved ticks). */
  function printedBy(section: KotSection): string {
    const names = map.printers.filter((p) => p.section_ids.includes(section.id)).map((p) => p.agent_id);
    return names.length ? `Printed by ${names.join(", ")}` : "No printer ticked yet: prints on the main KOT printer";
  }

  /** The other section of the same branch a category is in now (ticking moves it). */
  function sectionOf(categoryId: string, d: SectionDraft): KotSection | undefined {
    return map.sections.find(
      (s) => s.id !== d.id && s.branch_id === d.branch_id && s.category_ids.includes(categoryId),
    );
  }

  /** The other section of the same branch an item is in now (ticking moves it). */
  function sectionOfItem(itemId: string, d: SectionDraft): KotSection | undefined {
    return map.sections.find(
      (s) => s.id !== d.id && s.branch_id === d.branch_id && (s.item_ids || []).includes(itemId),
    );
  }

  function openAdd() {
    setFormError(null);
    setItemQuery("");
    setDraft({ id: null, name: "", branch_id: defaultBranch, category_ids: [], item_ids: [] });
  }

  function openEdit(section: KotSection) {
    setFormError(null);
    setItemQuery("");
    setDraft({
      id: section.id,
      name: section.name,
      branch_id: section.branch_id,
      category_ids: [...section.category_ids],
      item_ids: [...(section.item_ids || [])],
    });
  }

  function toggleItem(id: string, on: boolean) {
    setDraft((d) =>
      d
        ? {
            ...d,
            item_ids: on
              ? d.item_ids.includes(id)
                ? d.item_ids
                : [...d.item_ids, id]
              : d.item_ids.filter((i) => i !== id),
          }
        : d,
    );
  }

  function toggleCategory(id: string, on: boolean) {
    setDraft((d) =>
      d
        ? {
            ...d,
            category_ids: on
              ? d.category_ids.includes(id)
                ? d.category_ids
                : [...d.category_ids, id]
              : d.category_ids.filter((c) => c !== id),
          }
        : d,
    );
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!draft || busy) return;
    const name = draft.name.trim();
    if (!name) {
      setFormError("Enter a name for the section.");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      if (draft.id) {
        await api(`${base}${draft.id}/`, {
          method: "PATCH",
          ...opsApi,
          body: { name, category_ids: draft.category_ids, item_ids: draft.item_ids },
        });
      } else {
        await api(base, {
          method: "POST",
          ...opsApi,
          body: {
            name,
            ...(draft.branch_id ? { branch_id: draft.branch_id } : {}),
            category_ids: draft.category_ids,
            item_ids: draft.item_ids,
          },
        });
      }
      setDraft(null);
      setError(null);
      await onChanged();
    } catch (err) {
      setFormError(errorText(err, "Could not save the section"));
    } finally {
      setBusy(false);
    }
  }

  async function remove(section: KotSection) {
    const ok = await confirm({
      title: `Delete KOT section “${section.name}”?`,
      body: "Its categories and single items go back to the printer with KOT ticked. A printer that only printed this section will print nothing until you tick something else.",
      confirmLabel: "Delete section",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await api(`${base}${section.id}/`, { method: "DELETE", ...opsApi });
      setError(null);
      await onChanged();
    } catch (err) {
      setError(errorText(err, "Could not delete the section"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="ops-kot-sections-head">
      {dialog}
      <div className="admin-panel-head">
        <h2 id="ops-kot-sections-head">KOT sections</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="plus"
          label="Add section"
          showLabel
          disabled={busy}
          onClick={openAdd}
        />
        <p className="muted">
          Send some menu categories or single items to another printer, e.g. juices to the juice
          counter and Masala Tea to the tea counter (an item&apos;s own section wins over its
          category&apos;s). Then tick the section on that printer above. Everything else prints on
          the printer with KOT ticked.
        </p>
      </div>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {map.sections.length === 0 ? (
        <AdminEmptyState
          icon="restaurant"
          title="No KOT sections"
          description="All kitchen tickets print on the printer with KOT ticked. Add a section only when some categories or items should print somewhere else."
          actionLabel="Add section"
          onAction={openAdd}
        />
      ) : (
        <ul className="lines">
          {map.sections.map((s) => (
            <li key={s.id}>
              <span>
                <strong>{s.name}</strong>
                <span className="muted">
                  {[multiBranch ? branchName.get(s.branch_id) || "" : "", printedBy(s)]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                {s.category_ids.length || s.item_ids?.length ? (
                  <span className="printer-map-chips">
                    {s.category_ids.map((id) => (
                      <span key={id} className="printer-map-chip">
                        {categoryName.get(id) || "Removed category"}
                      </span>
                    ))}
                    {(s.item_ids || []).map((id) => (
                      <span key={id} className="printer-map-chip printer-map-chip-item" title="Single item">
                        + {itemById.get(id)?.name || "Removed item"}
                      </span>
                    ))}
                  </span>
                ) : (
                  <span className="muted">No categories or items yet</span>
                )}
              </span>
              <span style={{ display: "flex", gap: "0.25rem" }}>
                <AdminAction
                  icon="edit"
                  label={`Edit ${s.name}`}
                  disabled={busy}
                  onClick={() => openEdit(s)}
                />
                <AdminAction
                  icon="trash"
                  label={`Delete ${s.name}`}
                  disabled={busy}
                  onClick={() => void remove(s)}
                />
              </span>
            </li>
          ))}
        </ul>
      )}

      <AdminDrawer
        open={Boolean(draft)}
        title={draft?.id ? "Edit KOT section" : "Add KOT section"}
        onClose={() => setDraft(null)}
      >
        {draft ? (
          <form onSubmit={save}>
            <div className="field">
              <label htmlFor="kot-section-name">Name</label>
              <input
                id="kot-section-name"
                value={draft.name}
                maxLength={KOT_SECTION_NAME_MAX}
                placeholder="Juice counter, Bar, Tandoor…"
                required
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              />
            </div>
            {multiBranch && !draft.id ? (
              <div className="field">
                <label htmlFor="kot-section-branch">Branch</label>
                <select
                  id="kot-section-branch"
                  value={draft.branch_id}
                  onChange={(e) => setDraft({ ...draft, branch_id: e.target.value })}
                >
                  {map.branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
            <fieldset className="printer-map-ticks">
              <legend>Categories</legend>
              {map.categories.length === 0 ? (
                <p className="muted">This shop has no menu categories yet.</p>
              ) : (
                map.categories.map((c) => {
                  const other = sectionOf(c.id, draft);
                  return (
                    <PrinterTickBox
                      key={c.id}
                      id={`kot-section-cat-${c.id}`}
                      title={c.name}
                      hint={other ? `Now in ${other.name}. Ticking moves it here.` : undefined}
                      checked={draft.category_ids.includes(c.id)}
                      disabled={busy}
                      onChange={(on) => toggleCategory(c.id, on)}
                    />
                  );
                })
              )}
            </fieldset>
            <fieldset className="printer-map-ticks" style={{ marginTop: "0.75rem" }}>
              <legend>Single items</legend>
              <p className="muted" style={{ margin: "0 0 0.4rem" }}>
                For a dish that should print here while the rest of its category prints elsewhere.
              </p>
              <div className="field">
                <label htmlFor="kot-section-item-search">Find a menu item</label>
                <input
                  id="kot-section-item-search"
                  type="search"
                  value={itemQuery}
                  placeholder="e.g. Tea"
                  autoComplete="off"
                  onChange={(e) => setItemQuery(e.target.value)}
                />
              </div>
              {[
                ...draft.item_ids.map((id) => itemById.get(id)).filter((i) => i !== undefined),
                ...matchMenuItems(items, itemQuery).filter((i) => !draft.item_ids.includes(i.id)),
              ].map((item) => {
                const other = sectionOfItem(item.id, draft);
                const category = item.category_id ? categoryName.get(item.category_id) : undefined;
                return (
                  <PrinterTickBox
                    key={item.id}
                    id={`kot-section-item-${item.id}`}
                    title={item.name}
                    hint={
                      other
                        ? `Now in ${other.name}. Ticking moves it here.`
                        : category
                          ? `In ${category}.`
                          : undefined
                    }
                    checked={draft.item_ids.includes(item.id)}
                    disabled={busy}
                    onChange={(on) => toggleItem(item.id, on)}
                  />
                );
              })}
              {itemQuery.trim() && matchMenuItems(items, itemQuery).length === 0 ? (
                <p className="muted">No menu item matches “{itemQuery.trim()}”.</p>
              ) : null}
            </fieldset>
            {formError ? (
              <div className="error" role="alert" style={{ marginTop: "0.75rem" }}>
                {formError}
              </div>
            ) : null}
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <AdminAction
                type="submit"
                className="btn btn-primary"
                icon="save"
                label={busy ? "Saving…" : draft.id ? "Save section" : "Add section"}
                showLabel
                disabled={busy || !draft.name.trim()}
              />
              <AdminAction
                className="btn btn-ghost"
                icon="close"
                label="Cancel"
                showLabel
                onClick={() => setDraft(null)}
              />
            </div>
          </form>
        ) : null}
      </AdminDrawer>
    </section>
  );
}

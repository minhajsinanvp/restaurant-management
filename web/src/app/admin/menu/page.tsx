"use client";

import { FormEvent, Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Item = {
  id: string; name: string; description: string | null; price: number;
  available: boolean; is_veg: boolean; is_favourite: boolean;
  category_id: string; category_name: string; category_active: boolean;
};
type Category = { id: string; name: string; is_active: boolean };

const emptyForm = {
  name: "", price: "", category: "", description: "", is_veg: true, is_favourite: false,
};

function MenuPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const focusItemId = searchParams.get("item");
  const openedFromSearch = useRef<string | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [open, setOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [form, setForm] = useState(emptyForm);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function load() {
    const [m, c] = await Promise.all([
      apiFetch<Paginated<Item> | Item[]>("/menu-items/"),
      apiFetch<Paginated<Category> | Category[]>("/categories/"),
    ]);
    setItems(unwrapList(m));
    setCategories(unwrapList(c));
  }

  useEffect(() => { load(); }, []);

  function closePanel() {
    setOpen(false);
    setEditingId(null);
    setError("");
    setForm(emptyForm);
  }

  function openAdd() {
    setEditingId(null);
    setError("");
    setForm({
      ...emptyForm,
      category: categories.find((c) => c.is_active)?.id || categories[0]?.id || "",
    });
    setOpen(true);
  }

  function openEdit(item: Item) {
    setEditingId(item.id);
    setError("");
    setForm({
      name: item.name,
      price: String(item.price),
      category: item.category_id,
      description: item.description || "",
      is_veg: item.is_veg,
      is_favourite: !!item.is_favourite,
    });
    setOpen(true);
  }

  useEffect(() => {
    if (!focusItemId || !items.length) return;
    if (openedFromSearch.current === focusItemId) return;
    const item = items.find((i) => i.id === focusItemId);
    if (!item) return;
    openedFromSearch.current = focusItemId;
    setHighlightId(focusItemId);
    openEdit(item);
    requestAnimationFrame(() => {
      document.getElementById(`menu-item-${focusItemId}`)?.scrollIntoView({
        behavior: "smooth",
        block: "center",
      });
    });
    router.replace("/admin/menu", { scroll: false });
    const t = setTimeout(() => setHighlightId(null), 2800);
    return () => clearTimeout(t);
    // openEdit is stable enough via closure on categories/items; intentional once-per-id
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusItemId, items, router]);

  async function toggleAvailable(id: string, available: boolean) {
    await apiFetch(`/menu-items/${id}/`, { method: "PATCH", body: JSON.stringify({ available: !available }) });
    load();
  }

  async function toggleFavourite(id: string, isFavourite: boolean) {
    await apiFetch(`/menu-items/${id}/`, {
      method: "PATCH",
      body: JSON.stringify({ is_favourite: !isFavourite }),
    });
    load();
  }

  async function saveItem(e: FormEvent) {
    e.preventDefault();
    if (!form.category || !form.name.trim()) return;
    setSaving(true);
    setError("");
    const body = {
      name: form.name.trim(),
      price: Number(form.price),
      category: form.category,
      description: form.description.trim() || null,
      is_veg: form.is_veg,
      is_favourite: form.is_favourite,
    };
    try {
      if (editingId) {
        await apiFetch(`/menu-items/${editingId}/`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
      } else {
        await apiFetch("/menu-items/", {
          method: "POST",
          body: JSON.stringify({ ...body, available: true }),
        });
      }
      closePanel();
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save menu item.");
    } finally {
      setSaving(false);
    }
  }

  const categoryOptions = categories.filter((c) => {
    if (c.is_active) return true;
    return editingId != null && form.category === c.id;
  });

  const favCount = items.filter((i) => i.is_favourite).length;

  return (
    <AdminGuard>
      <div className="page-head">
        <div>
          <h1>Menu</h1>
          <p>
            {items.filter((i) => i.available && i.category_active).length} of {items.length} items visible to staff
            {favCount > 0 ? ` · ${favCount} favourites` : ""}.
          </p>
        </div>
        <button className="btn btn-primary" type="button" onClick={openAdd}>Add menu item</button>
      </div>
      <div className="menu-grid">
        {items.map((item) => {
          const staffVisible = item.available && item.category_active;
          return (
          <article
            key={item.id}
            id={`menu-item-${item.id}`}
            className={`menu-card${staffVisible ? "" : " is-off"}${highlightId === item.id ? " is-search-hit" : ""}`}
          >
            <div className="menu-card-head">
              <strong>{item.name}</strong>
              <span>₹{item.price}</span>
            </div>
            <p>
              {item.category_name} · {item.is_veg ? "Veg" : "Non-veg"}
              {!item.category_active ? (
                <span className="menu-cat-off"> · Category off</span>
              ) : null}
            </p>
            <div className="menu-card-foot">
              <span className={`menu-avail-label${item.available ? " is-on" : ""}`}>
                {!item.category_active
                  ? "Hidden (category off)"
                  : item.available
                    ? "Available"
                    : "Unavailable"}
              </span>
              <div className="menu-card-foot-actions">
                <button
                  type="button"
                  className={`icon-btn menu-star-btn${item.is_favourite ? " is-on" : ""}`}
                  aria-label={item.is_favourite ? "Remove favourite" : "Mark favourite"}
                  aria-pressed={item.is_favourite}
                  title={item.is_favourite ? "Remove favourite" : "Mark as favourite / special"}
                  onClick={() => toggleFavourite(item.id, item.is_favourite)}
                >
                  <span className="material-symbols-outlined">
                    {item.is_favourite ? "star" : "star_outline"}
                  </span>
                </button>
                <button
                  type="button"
                  className="icon-btn menu-edit-btn"
                  aria-label={`Edit ${item.name}`}
                  title="Edit"
                  onClick={() => openEdit(item)}
                >
                  <span className="material-symbols-outlined">edit</span>
                </button>
                <button
                  type="button"
                  className={`toggle${item.available ? " on" : ""}`}
                  aria-label={item.available ? "Mark unavailable" : "Mark available"}
                  aria-pressed={item.available}
                  onClick={() => toggleAvailable(item.id, item.available)}
                />
              </div>
            </div>
          </article>
          );
        })}
      </div>
      <Offcanvas
        open={open}
        title={editingId ? "Edit menu item" : "Add menu item"}
        onClose={closePanel}
        onSubmit={saveItem}
        submitLabel={saving ? "Saving…" : editingId ? "Save changes" : "Add item"}
        submitDisabled={!form.category || !form.name.trim() || saving}
      >
        {error ? <p className="form-error">{error}</p> : null}
        <div className="field"><label>Name</label><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Chicken Biryani" required /></div>
        <div className="field"><label>Price (₹)</label><input type="number" min="0" step="0.01" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} placeholder="220" required /></div>
        <div className="field">
          <label>Category</label>
          <div className="field-select-wrap">
            <select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} required>
              {categoryOptions.length === 0 ? (
                <option value="">No categories</option>
              ) : (
                categoryOptions.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.is_active ? c.name : `${c.name} (inactive)`}
                  </option>
                ))
              )}
            </select>
          </div>
        </div>
        <div className="field"><label>Description</label><textarea rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Optional" /></div>
        <label className="field-check">
          <input type="checkbox" checked={form.is_veg} onChange={(e) => setForm({ ...form, is_veg: e.target.checked })} />
          Vegetarian item
        </label>
        <label className="field-check">
          <input type="checkbox" checked={form.is_favourite} onChange={(e) => setForm({ ...form, is_favourite: e.target.checked })} />
          Favourite / special (shows in app Favourites tab)
        </label>
      </Offcanvas>
    </AdminGuard>
  );
}

export default function MenuPage() {
  return (
    <Suspense fallback={<AdminGuard><p className="meta-line">Loading menu…</p></AdminGuard>}>
      <MenuPageInner />
    </Suspense>
  );
}

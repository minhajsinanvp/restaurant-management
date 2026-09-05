"use client";

import { FormEvent, Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { useAppNotice } from "@/components/ui/useAppNotice";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Item = {
  id: string; name: string; description: string | null; price: number;
  price_half?: number | null;
  price_three_quarter?: number | null;
  price_quarter?: number | null;
  available: boolean; is_veg: boolean; is_favourite: boolean;
  category_id: string; category_name: string; category_active: boolean;
  station: string | null;
};
type Category = { id: string; name: string; is_active: boolean; station: string | null };
type Station = { id: string; name: string; is_active: boolean };

const emptyForm = {
  name: "",
  price: "",
  price_half: "",
  price_three_quarter: "",
  price_quarter: "",
  category: "",
  station: "",
  description: "",
  is_veg: true,
  is_favourite: false,
};

function parseOptionalPrice(raw: string): number | null {
  const t = raw.trim();
  if (!t) return null;
  const n = Number(t);
  if (!Number.isFinite(n) || n < 0) return null;
  return Math.round(n);
}

function MenuPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const focusItemId = searchParams.get("item");
  const openedFromSearch = useRef<string | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [stations, setStations] = useState<Station[]>([]);
  const [open, setOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [form, setForm] = useState(emptyForm);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const { success, dialog } = useAppNotice();

  async function load() {
    const [m, c, s] = await Promise.all([
      apiFetch<Paginated<Item> | Item[]>("/menu-items/"),
      apiFetch<Paginated<Category> | Category[]>("/categories/"),
      apiFetch<Paginated<Station> | Station[]>("/kitchen-stations/").catch(() => []),
    ]);
    setItems(unwrapList(m));
    setCategories(unwrapList(c));
    setStations(unwrapList(s).filter((x) => x.is_active));
  }

  function stationLabel(item: Item) {
    if (item.station) {
      return stations.find((s) => s.id === item.station)?.name || "Station";
    }
    const cat = categories.find((c) => c.id === item.category_id);
    if (cat?.station) {
      const name = stations.find((s) => s.id === cat.station)?.name;
      return name ? `${name} (category)` : "Category station";
    }
    return null;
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
      station: "",
    });
    setOpen(true);
  }

  function openEdit(item: Item) {
    setEditingId(item.id);
    setError("");
    setForm({
      name: item.name,
      price: String(item.price),
      price_half: item.price_half != null ? String(item.price_half) : "",
      price_three_quarter:
        item.price_three_quarter != null ? String(item.price_three_quarter) : "",
      price_quarter: item.price_quarter != null ? String(item.price_quarter) : "",
      category: item.category_id,
      station: item.station || "",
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
      price_half: parseOptionalPrice(form.price_half),
      price_three_quarter: parseOptionalPrice(form.price_three_quarter),
      price_quarter: parseOptionalPrice(form.price_quarter),
      category: form.category,
      station: form.station || null,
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
        closePanel();
        load();
        success("Item updated", `${body.name} saved to the menu.`);
      } else {
        await apiFetch("/menu-items/", {
          method: "POST",
          body: JSON.stringify({ ...body, available: true }),
        });
        closePanel();
        load();
        success("Item added", `${body.name} is on the menu.`);
      }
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
      {dialog}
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
              {(() => {
                const st = stationLabel(item);
                return st ? ` · ${st}` : "";
              })()}
              {item.price_half != null ||
              item.price_three_quarter != null ||
              item.price_quarter != null ? (
                <span className="menu-portion-meta">
                  {" "}
                  · Portions
                  {item.price_three_quarter != null
                    ? ` · ¾ ₹${item.price_three_quarter}`
                    : ""}
                  {item.price_half != null ? ` · Half ₹${item.price_half}` : ""}
                  {item.price_quarter != null ? ` · ¼ ₹${item.price_quarter}` : ""}
                </span>
              ) : null}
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
        <div className="field"><label>Full price (₹)</label><input type="number" min="0" step="1" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} placeholder="220" required /></div>
        <div className="field-row portion-price-row">
          <div className="field">
            <label>¾ price (optional)</label>
            <input
              type="number"
              min="0"
              step="1"
              value={form.price_three_quarter}
              onChange={(e) => setForm({ ...form, price_three_quarter: e.target.value })}
              placeholder="—"
            />
          </div>
          <div className="field">
            <label>Half price (optional)</label>
            <input
              type="number"
              min="0"
              step="1"
              value={form.price_half}
              onChange={(e) => setForm({ ...form, price_half: e.target.value })}
              placeholder="—"
            />
          </div>
          <div className="field">
            <label>¼ price (optional)</label>
            <input
              type="number"
              min="0"
              step="1"
              value={form.price_quarter}
              onChange={(e) => setForm({ ...form, price_quarter: e.target.value })}
              placeholder="—"
            />
          </div>
        </div>
        <p className="meta-line" style={{ marginTop: -4, marginBottom: 12 }}>
          Leave blank if that plate size not sold. Staff pick size when adding.
        </p>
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
        <div className="field">
          <label>Kitchen station (optional override)</label>
          <div className="field-select-wrap">
            <select
              value={form.station}
              onChange={(e) => setForm({ ...form, station: e.target.value })}
            >
              <option value="">Use category station</option>
              {stations.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
              {form.station && !stations.some((s) => s.id === form.station) ? (
                <option value={form.station}>Current (inactive)</option>
              ) : null}
            </select>
          </div>
          <p className="meta-line" style={{ marginTop: 6 }}>
            Leave blank to inherit the category station for KOT routing.
          </p>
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

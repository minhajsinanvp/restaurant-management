"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Item = {
  id: string; name: string; description: string | null; price: number;
  available: boolean; is_veg: boolean; category_id: string; category_name: string;
  category_active: boolean;
};
type Category = { id: string; name: string; active: boolean };

const emptyForm = { name: "", price: "", category: "", description: "", is_veg: true };

export default function MenuPage() {
  const [items, setItems] = useState<Item[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);

  async function load() {
    const [m, c] = await Promise.all([
      apiFetch<Paginated<Item> | Item[]>("/menu-items/"),
      apiFetch<Paginated<Category> | Category[]>("/categories/"),
    ]);
    setItems(unwrapList(m));
    setCategories(unwrapList(c));
  }

  useEffect(() => { load(); }, []);

  function openAdd() {
    setForm({ ...emptyForm, category: categories[0]?.id || "" });
    setOpen(true);
  }

  async function toggleAvailable(id: string, available: boolean) {
    await apiFetch(`/menu-items/${id}/`, { method: "PATCH", body: JSON.stringify({ available: !available }) });
    load();
  }

  async function saveItem(e: FormEvent) {
    e.preventDefault();
    if (!form.category) return;
    await apiFetch("/menu-items/", {
      method: "POST",
      body: JSON.stringify({
        name: form.name, price: Number(form.price), category: form.category,
        description: form.description, is_veg: form.is_veg, available: true,
      }),
    });
    setOpen(false);
    load();
  }

  return (
    <AdminGuard>
      <div className="page-head">
        <div><h1>Menu</h1><p>{items.filter((i) => i.available && i.category_active).length} of {items.length} items visible to staff.</p></div>
        <button className="btn btn-primary" type="button" onClick={openAdd}>Add menu item</button>
      </div>
      <div className="menu-grid">
        {items.map((item) => {
          const staffVisible = item.available && item.category_active;
          return (
          <article key={item.id} className={`menu-card${staffVisible ? "" : " is-off"}`}>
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
              <button
                type="button"
                className={`toggle${item.available ? " on" : ""}`}
                aria-label={item.available ? "Mark unavailable" : "Mark available"}
                aria-pressed={item.available}
                onClick={() => toggleAvailable(item.id, item.available)}
              />
            </div>
          </article>
          );
        })}
      </div>
      <Offcanvas
        open={open}
        title="Add menu item"
        onClose={() => setOpen(false)}
        onSubmit={saveItem}
        submitLabel="Add item"
        submitDisabled={!form.category}
      >
        <div className="field"><label>Name</label><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Chicken Biryani" required /></div>
        <div className="field"><label>Price (₹)</label><input type="number" min="0" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} placeholder="220" required /></div>
        <div className="field">
          <label>Category</label>
          <select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} required>
            {categories.filter((c) => c.active).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <div className="field"><label>Description</label><textarea rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Optional" /></div>
        <label className="field-check">
          <input type="checkbox" checked={form.is_veg} onChange={(e) => setForm({ ...form, is_veg: e.target.checked })} />
          Vegetarian item
        </label>
      </Offcanvas>
    </AdminGuard>
  );
}

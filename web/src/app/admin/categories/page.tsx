"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Category = {
  id: string;
  name: string;
  sort_order: number;
  active: boolean;
  item_count: number;
};

export default function CategoriesPage() {
  const [categories, setCategories] = useState<Category[]>([]);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");

  async function load() {
    setCategories(unwrapList(await apiFetch<Paginated<Category> | Category[]>("/categories/")));
  }

  useEffect(() => { load(); }, []);

  async function addCategory(e: FormEvent) {
    e.preventDefault();
    await apiFetch("/categories/", { method: "POST", body: JSON.stringify({ name, sort_order: categories.length + 1 }) });
    setName("");
    setOpen(false);
    load();
  }

  async function toggleActive(id: string, active: boolean) {
    await apiFetch(`/categories/${id}/`, { method: "PATCH", body: JSON.stringify({ active: !active }) });
    load();
  }

  return (
    <AdminGuard>
      <div className="page-head">
        <div>
          <h1>Categories</h1>
          <p>
            Turn a category off to hide all its menu items from staff ordering.
            Items are kept — turn it back on to show them again.
          </p>
        </div>
        <button className="btn btn-primary" type="button" onClick={() => { setName(""); setOpen(true); }}>
          Add category
        </button>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Category</th>
              <th>Items</th>
              <th>Sort</th>
              <th>Visible to staff</th>
            </tr>
          </thead>
          <tbody>
            {categories.map((c) => (
              <tr key={c.id}>
                <td className="mono">{c.name}</td>
                <td>{c.item_count}</td>
                <td>{c.sort_order}</td>
                <td>
                  <div className="cat-toggle-cell">
                    <span className={`menu-avail-label${c.active ? " is-on" : ""}`}>
                      {c.active ? "On" : "Off"}
                    </span>
                    <button
                      type="button"
                      className={`toggle${c.active ? " on" : ""}`}
                      aria-label={c.active ? `Hide ${c.name} from staff` : `Show ${c.name} to staff`}
                      aria-pressed={c.active}
                      onClick={() => toggleActive(c.id, c.active)}
                    />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Offcanvas open={open} title="Add category" onClose={() => setOpen(false)} onSubmit={addCategory} submitLabel="Add category">
        <div className="field">
          <label>Category name</label>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Biryani" required autoFocus />
        </div>
      </Offcanvas>
    </AdminGuard>
  );
}

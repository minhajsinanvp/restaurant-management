"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminShell } from "@/components/AdminShell";
import { api, ApiError } from "@/lib/api";
import { useAdminSession } from "@/lib/useAdminSession";
import type { Category, MenuItem } from "@/lib/types";

export default function MenuPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [categories, setCategories] = useState<Category[]>([]);
  const [items, setItems] = useState<MenuItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [catName, setCatName] = useState("");
  const [editingCatId, setEditingCatId] = useState<string | null>(null);

  const [itemName, setItemName] = useState("");
  const [itemPrice, setItemPrice] = useState("");
  const [itemCategory, setItemCategory] = useState("");
  const [editingItemId, setEditingItemId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [cats, menu] = await Promise.all([
        api<Category[]>("/catalog/categories/"),
        api<MenuItem[]>("/catalog/items/"),
      ]);
      setCategories(cats);
      setItems(menu);
      setItemCategory((prev) => prev || cats[0]?.id || "");
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  function resetItemForm() {
    setEditingItemId(null);
    setItemName("");
    setItemPrice("");
    setItemCategory(categories[0]?.id || "");
  }

  function resetCatForm() {
    setEditingCatId(null);
    setCatName("");
  }

  async function saveCategory(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (editingCatId) {
        await api(`/catalog/categories/${editingCatId}/`, {
          method: "PATCH",
          body: { name: catName.trim() },
        });
      } else {
        await api("/catalog/categories/", {
          method: "POST",
          body: { name: catName.trim(), sort_order: categories.length },
        });
      }
      resetCatForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Category failed");
    } finally {
      setBusy(false);
    }
  }

  async function deactivateCategory(cat: Category) {
    if (!window.confirm(`Remove category “${cat.name}” from menu? (soft — can restore later via API)`)) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api(`/catalog/categories/${cat.id}/`, { method: "DELETE" });
      if (editingCatId === cat.id) resetCatForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Category remove failed");
    } finally {
      setBusy(false);
    }
  }

  function startEditCategory(cat: Category) {
    setEditingCatId(cat.id);
    setCatName(cat.name);
  }

  async function saveItem(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (editingItemId) {
        await api(`/catalog/items/${editingItemId}/`, {
          method: "PATCH",
          body: {
            category_id: itemCategory,
            name: itemName.trim(),
            base_price: itemPrice,
          },
        });
      } else {
        await api("/catalog/items/", {
          method: "POST",
          body: {
            category_id: itemCategory,
            name: itemName.trim(),
            base_price: itemPrice,
          },
        });
      }
      resetItemForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Item failed");
    } finally {
      setBusy(false);
    }
  }

  function startEditItem(item: MenuItem) {
    setEditingItemId(item.id);
    setItemName(item.name);
    setItemPrice(item.base_price);
    setItemCategory(item.category);
  }

  async function deactivateItem(item: MenuItem) {
    if (!window.confirm(`Remove “${item.name}” from menu?`)) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/catalog/items/${item.id}/`, { method: "DELETE" });
      if (editingItemId === item.id) resetItemForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Item remove failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>
      {error ? <div className="error">{error}</div> : null}
      <div className="grid-2">
        <section className="panel">
          <h1>Categories</h1>
          <ul style={{ margin: "0 0 1rem", paddingLeft: 0, listStyle: "none" }}>
            {categories.map((c) => (
              <li
                key={c.id}
                style={{
                  display: "flex",
                  gap: "0.5rem",
                  alignItems: "center",
                  marginBottom: "0.45rem",
                  flexWrap: "wrap",
                }}
              >
                <strong>{c.name}</strong>
                <span className="muted">· {c.slug}</span>
                <button
                  type="button"
                  className="btn btn-ghost"
                  style={{ padding: "0.25rem 0.5rem", fontSize: "0.8rem" }}
                  disabled={busy}
                  onClick={() => startEditCategory(c)}
                >
                  Edit
                </button>
                <button
                  type="button"
                  className="btn btn-danger"
                  style={{ padding: "0.25rem 0.5rem", fontSize: "0.8rem" }}
                  disabled={busy}
                  onClick={() => void deactivateCategory(c)}
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
          <form onSubmit={saveCategory}>
            <div className="field">
              <label htmlFor="cat">
                {editingCatId ? "Edit category" : "New category"}
              </label>
              <input
                id="cat"
                value={catName}
                onChange={(e) => setCatName(e.target.value)}
                required
              />
            </div>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <button className="btn btn-primary" type="submit" disabled={busy}>
                {editingCatId ? "Save category" : "Add category"}
              </button>
              {editingCatId ? (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={resetCatForm}
                >
                  Cancel
                </button>
              ) : null}
            </div>
          </form>
        </section>

        <section className="panel">
          <h2>{editingItemId ? "Edit menu item" : "Add menu item"}</h2>
          <form onSubmit={saveItem}>
            <div className="field">
              <label htmlFor="icat">Category</label>
              <select
                id="icat"
                value={itemCategory}
                onChange={(e) => setItemCategory(e.target.value)}
                required
              >
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="iname">Name</label>
              <input
                id="iname"
                value={itemName}
                onChange={(e) => setItemName(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="iprice">Base price (₹)</label>
              <input
                id="iprice"
                value={itemPrice}
                onChange={(e) => setItemPrice(e.target.value)}
                placeholder="120.00"
                required
              />
            </div>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <button
                className="btn btn-primary"
                type="submit"
                disabled={busy || !itemCategory}
              >
                {editingItemId ? "Save item" : "Add item"}
              </button>
              {editingItemId ? (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={resetItemForm}
                >
                  Cancel
                </button>
              ) : null}
            </div>
          </form>
        </section>
      </div>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>Menu items</h2>
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Category</th>
              <th>Price</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id}>
                <td>{item.name}</td>
                <td>{item.category_name}</td>
                <td>
                  ₹{item.variants[0]?.price ?? item.base_price}
                  {item.variants[0] ? ` · ${item.variants[0].name}` : ""}
                </td>
                <td>
                  <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ padding: "0.3rem 0.5rem", fontSize: "0.8rem" }}
                      disabled={busy}
                      onClick={() => startEditItem(item)}
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger"
                      style={{ padding: "0.3rem 0.5rem", fontSize: "0.8rem" }}
                      disabled={busy}
                      onClick={() => void deactivateItem(item)}
                    >
                      Remove
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </AdminShell>
  );
}

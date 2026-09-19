"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import type { Category, MenuItem, MenuItemVariant, TaxProfile } from "@/lib/admin/types";

export default function MenuPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [categories, setCategories] = useState<Category[]>([]);
  const [items, setItems] = useState<MenuItem[]>([]);
  const [taxProfiles, setTaxProfiles] = useState<TaxProfile[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [catName, setCatName] = useState("");
  const [editingCatId, setEditingCatId] = useState<string | null>(null);

  const [itemName, setItemName] = useState("");
  const [itemPrice, setItemPrice] = useState("");
  const [itemCategory, setItemCategory] = useState("");
  const [itemTaxProfile, setItemTaxProfile] = useState("");
  const [editingItemId, setEditingItemId] = useState<string | null>(null);

  const [variantItemId, setVariantItemId] = useState("");
  const [variantName, setVariantName] = useState("");
  const [variantPrice, setVariantPrice] = useState("");
  const [editingVariantId, setEditingVariantId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [cats, menu, taxes] = await Promise.all([
        api<Category[]>("/catalog/categories/"),
        api<MenuItem[]>("/catalog/items/"),
        api<TaxProfile[]>("/tax-profiles/"),
      ]);
      setCategories(cats);
      setItems(menu);
      setTaxProfiles(taxes);
      setItemCategory((prev) => prev || cats[0]?.id || "");
      setVariantItemId((prev) => prev || menu[0]?.id || "");
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  function resetItemForm() {
    setEditingItemId(null);
    setItemName("");
    setItemPrice("");
    setItemCategory(categories[0]?.id || "");
    setItemTaxProfile("");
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
            tax_profile_id: itemTaxProfile || null,
          },
        });
      } else {
        await api("/catalog/items/", {
          method: "POST",
          body: {
            category_id: itemCategory,
            name: itemName.trim(),
            base_price: itemPrice,
            tax_profile_id: itemTaxProfile || null,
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
    setItemTaxProfile(item.tax_profile_id || "");
  }

  async function deactivateItem(item: MenuItem) {
    if (!window.confirm(`Remove “${item.name}” from menu?`)) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/catalog/items/${item.id}/`, { method: "DELETE" });
      if (editingItemId === item.id) resetItemForm();
      if (variantItemId === item.id) {
        setVariantItemId("");
        resetVariantForm();
      }
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Item remove failed");
    } finally {
      setBusy(false);
    }
  }

  function resetVariantForm() {
    setEditingVariantId(null);
    setVariantName("");
    setVariantPrice("");
  }

  const variantItem = items.find((i) => i.id === variantItemId) || null;

  async function saveVariant(e: FormEvent) {
    e.preventDefault();
    if (!variantItemId) return;
    setBusy(true);
    setError(null);
    try {
      if (editingVariantId) {
        await api(`/catalog/variants/${editingVariantId}/`, {
          method: "PATCH",
          body: { name: variantName.trim(), price: variantPrice },
        });
      } else {
        await api(`/catalog/items/${variantItemId}/variants/`, {
          method: "POST",
          body: {
            name: variantName.trim(),
            price: variantPrice,
            sort_order: variantItem?.variants.length ?? 0,
          },
        });
      }
      resetVariantForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Variant failed");
    } finally {
      setBusy(false);
    }
  }

  function startEditVariant(v: MenuItemVariant) {
    setEditingVariantId(v.id);
    setVariantName(v.name);
    setVariantPrice(v.price);
  }

  async function deactivateVariant(v: MenuItemVariant) {
    if (!window.confirm(`Remove variant “${v.name}”?`)) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/catalog/variants/${v.id}/`, { method: "DELETE" });
      if (editingVariantId === v.id) resetVariantForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Variant remove failed");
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
            <div className="field">
              <label htmlFor="itax">Tax</label>
              <select
                id="itax"
                value={itemTaxProfile}
                onChange={(e) => setItemTaxProfile(e.target.value)}
              >
                <option value="">Shop default</option>
                {taxProfiles.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} ({t.rate_percent}%)
                    {t.is_default ? " · default" : ""}
                  </option>
                ))}
              </select>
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
              <th>Tax</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id}>
                <td>{item.name}</td>
                <td>{item.category_name}</td>
                <td>
                  {item.variants.length > 0
                    ? item.variants.map((v) => `${v.name} ₹${v.price}`).join(" · ")
                    : `₹${item.base_price}`}
                </td>
                <td className="muted">{item.tax_rate ?? "—"}%</td>
                <td>
                  <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ padding: "0.3rem 0.5rem", fontSize: "0.8rem" }}
                      disabled={busy}
                      onClick={() => {
                        setVariantItemId(item.id);
                        resetVariantForm();
                      }}
                    >
                      Variants
                    </button>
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

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>Variants</h2>
        <p className="muted">
          Half / Full etc. POS uses variant price when present; else base price.
        </p>
        <div className="field">
          <label htmlFor="vitem">Menu item</label>
          <select
            id="vitem"
            value={variantItemId}
            onChange={(e) => {
              setVariantItemId(e.target.value);
              resetVariantForm();
            }}
          >
            {items.map((i) => (
              <option key={i.id} value={i.id}>
                {i.name}
              </option>
            ))}
          </select>
        </div>
        {variantItem ? (
          <table className="table" style={{ marginBottom: "1rem" }}>
            <thead>
              <tr>
                <th>Name</th>
                <th>Price</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {variantItem.variants.map((v) => (
                <tr key={v.id}>
                  <td>{v.name}</td>
                  <td>₹{v.price}</td>
                  <td>
                    <div style={{ display: "flex", gap: "0.35rem" }}>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{ padding: "0.3rem 0.5rem", fontSize: "0.8rem" }}
                        disabled={busy}
                        onClick={() => startEditVariant(v)}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger"
                        style={{ padding: "0.3rem 0.5rem", fontSize: "0.8rem" }}
                        disabled={busy}
                        onClick={() => void deactivateVariant(v)}
                      >
                        Remove
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {variantItem.variants.length === 0 ? (
                <tr>
                  <td colSpan={3} className="muted">
                    No variants — sells at base ₹{variantItem.base_price}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        ) : null}
        <form onSubmit={saveVariant}>
          <div className="field">
            <label htmlFor="vname">
              {editingVariantId ? "Edit variant" : "New variant"}
            </label>
            <input
              id="vname"
              value={variantName}
              onChange={(e) => setVariantName(e.target.value)}
              placeholder="Half"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="vprice">Price (₹)</label>
            <input
              id="vprice"
              value={variantPrice}
              onChange={(e) => setVariantPrice(e.target.value)}
              placeholder="140.00"
              required
            />
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <button
              className="btn btn-primary"
              type="submit"
              disabled={busy || !variantItemId}
            >
              {editingVariantId ? "Save variant" : "Add variant"}
            </button>
            {editingVariantId ? (
              <button
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={resetVariantForm}
              >
                Cancel
              </button>
            ) : null}
          </div>
        </form>
      </section>
    </AdminShell>
  );
}

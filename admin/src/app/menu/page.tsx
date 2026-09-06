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
  const [itemName, setItemName] = useState("");
  const [itemPrice, setItemPrice] = useState("");
  const [itemCategory, setItemCategory] = useState("");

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

  async function createCategory(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/catalog/categories/", {
        method: "POST",
        body: { name: catName.trim(), sort_order: categories.length },
      });
      setCatName("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Category failed");
    } finally {
      setBusy(false);
    }
  }

  async function createItem(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/catalog/items/", {
        method: "POST",
        body: {
          category_id: itemCategory,
          name: itemName.trim(),
          base_price: itemPrice,
        },
      });
      setItemName("");
      setItemPrice("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Item failed");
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
          <ul style={{ margin: "0 0 1rem", paddingLeft: "1.1rem" }}>
            {categories.map((c) => (
              <li key={c.id}>
                <strong>{c.name}</strong>{" "}
                <span className="muted">· {c.slug}</span>
              </li>
            ))}
          </ul>
          <form onSubmit={createCategory}>
            <div className="field">
              <label htmlFor="cat">New category</label>
              <input
                id="cat"
                value={catName}
                onChange={(e) => setCatName(e.target.value)}
                required
              />
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              Add category
            </button>
          </form>
        </section>

        <section className="panel">
          <h2>Add menu item</h2>
          <form onSubmit={createItem}>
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
            <button className="btn btn-primary" type="submit" disabled={busy || !itemCategory}>
              Add item
            </button>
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
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </AdminShell>
  );
}

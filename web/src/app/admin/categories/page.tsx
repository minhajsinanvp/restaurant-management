"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Station = { id: string; name: string; is_active: boolean };

type Category = {
  id: string;
  name: string;
  sort_order: number;
  is_active: boolean;
  item_count: number;
  station: string | null;
};

export default function CategoriesPage() {
  const [categories, setCategories] = useState<Category[]>([]);
  const [stations, setStations] = useState<Station[]>([]);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [stationId, setStationId] = useState("");
  const [savingStation, setSavingStation] = useState<string | null>(null);

  async function load() {
    const [c, s] = await Promise.all([
      apiFetch<Paginated<Category> | Category[]>("/categories/"),
      apiFetch<Paginated<Station> | Station[]>("/kitchen-stations/").catch(() => []),
    ]);
    setCategories(unwrapList(c));
    setStations(unwrapList(s).filter((x) => x.is_active));
  }

  useEffect(() => {
    load();
  }, []);

  function stationName(id: string | null) {
    if (!id) return "—";
    return stations.find((s) => s.id === id)?.name || "—";
  }

  async function addCategory(e: FormEvent) {
    e.preventDefault();
    await apiFetch("/categories/", {
      method: "POST",
      body: JSON.stringify({
        name,
        sort_order: categories.length + 1,
        station: stationId || null,
      }),
    });
    setName("");
    setStationId("");
    setOpen(false);
    load();
  }

  async function toggleActive(id: string, isActive: boolean) {
    await apiFetch(`/categories/${id}/`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: !isActive }),
    });
    load();
  }

  async function setCategoryStation(id: string, next: string) {
    setSavingStation(id);
    try {
      await apiFetch(`/categories/${id}/`, {
        method: "PATCH",
        body: JSON.stringify({ station: next || null }),
      });
      setCategories((prev) =>
        prev.map((c) => (c.id === id ? { ...c, station: next || null } : c)),
      );
    } finally {
      setSavingStation(null);
    }
  }

  return (
    <AdminGuard>
      <div className="page-head">
        <div>
          <h1>Categories</h1>
          <p>
            Turn a category off to hide all its menu items from staff ordering.
            Assign a kitchen station so KOTs route to the right printer.
          </p>
        </div>
        <button
          className="btn btn-primary"
          type="button"
          onClick={() => {
            setName("");
            setStationId("");
            setOpen(true);
          }}
        >
          Add category
        </button>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Category</th>
              <th>Items</th>
              <th>Kitchen station</th>
              <th>Sort</th>
              <th>Visible to staff</th>
            </tr>
          </thead>
          <tbody>
            {categories.map((c) => (
              <tr key={c.id}>
                <td className="mono">{c.name}</td>
                <td>{c.item_count}</td>
                <td>
                  <div className="field-select-wrap" style={{ minWidth: 160, margin: 0 }}>
                    <select
                      aria-label={`Station for ${c.name}`}
                      value={c.station || ""}
                      disabled={savingStation === c.id}
                      onChange={(e) => setCategoryStation(c.id, e.target.value)}
                    >
                      <option value="">No station (default printer)</option>
                      {stations.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.name}
                        </option>
                      ))}
                      {c.station && !stations.some((s) => s.id === c.station) ? (
                        <option value={c.station}>{stationName(c.station)} (inactive)</option>
                      ) : null}
                    </select>
                  </div>
                </td>
                <td>{c.sort_order}</td>
                <td>
                  <div className="cat-toggle-cell">
                    <span className={`menu-avail-label${c.is_active ? " is-on" : ""}`}>
                      {c.is_active ? "On" : "Off"}
                    </span>
                    <button
                      type="button"
                      className={`toggle${c.is_active ? " on" : ""}`}
                      aria-label={
                        c.is_active ? `Hide ${c.name} from staff` : `Show ${c.name} to staff`
                      }
                      aria-pressed={c.is_active}
                      onClick={() => toggleActive(c.id, c.is_active)}
                    />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Offcanvas
        open={open}
        title="Add category"
        onClose={() => setOpen(false)}
        onSubmit={addCategory}
        submitLabel="Add category"
      >
        <div className="field">
          <label>Category name</label>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Biryani"
            required
            autoFocus
          />
        </div>
        <div className="field">
          <label>Kitchen station</label>
          <div className="field-select-wrap">
            <select value={stationId} onChange={(e) => setStationId(e.target.value)}>
              <option value="">No station (default printer)</option>
              {stations.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>
          <p className="meta-line" style={{ marginTop: 6 }}>
            Menu items inherit this unless they set their own station.
          </p>
        </div>
      </Offcanvas>
    </AdminGuard>
  );
}

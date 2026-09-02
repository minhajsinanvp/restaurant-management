"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import { formatTime12h } from "@/lib/orderTime";

type MenuHit = {
  id: string;
  name: string;
  price: number;
  available: boolean;
  is_veg: boolean;
  is_favourite?: boolean;
  category_name: string;
  category_active: boolean;
};

type TableHit = {
  id: string;
  name: string;
  status: string;
  seats: number;
};

type OrderHit = {
  id: string;
  table_id: string;
  table_name: string;
  status: string;
  placed_at: string;
  items: { name: string; qty: number }[];
};

type Props = {
  placeholder?: string;
  onTakeOrder: (tableId: string) => void;
  refreshToken?: number;
};

const OPEN_ORDER = new Set(["OPEN", "SENT", "READY", "TAKEN", "SERVED"]);

export function AdminGlobalSearch({
  placeholder = "Search menu, tables, orders…",
  onTakeOrder,
  refreshToken = 0,
}: Props) {
  const router = useRouter();
  const rootRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [menu, setMenu] = useState<MenuHit[]>([]);
  const [tables, setTables] = useState<TableHit[]>([]);
  const [orders, setOrders] = useState<OrderHit[]>([]);
  const cacheReady = useRef(false);

  useEffect(() => {
    cacheReady.current = false;
  }, [refreshToken]);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim().toLowerCase()), 140);
    return () => clearTimeout(t);
  }, [query]);

  const ensureCache = useCallback(async () => {
    if (cacheReady.current) return;
    setLoading(true);
    try {
      const [m, t, o] = await Promise.all([
        apiFetch<Paginated<MenuHit> | MenuHit[]>("/menu-items/"),
        apiFetch<Paginated<TableHit> | TableHit[]>("/tables/"),
        apiFetch<Paginated<OrderHit> | OrderHit[]>("/orders/"),
      ]);
      setMenu(unwrapList(m));
      setTables(unwrapList(t));
      setOrders(unwrapList(o));
      cacheReady.current = true;
    } catch {
      setMenu([]);
      setTables([]);
      setOrders([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) ensureCache();
  }, [open, ensureCache]);

  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  const menuHits = useMemo(() => {
    if (!debounced) return [];
    return menu
      .filter((item) => {
        if (!item.available || !item.category_active) return false;
        return (
          item.name.toLowerCase().includes(debounced) ||
          item.category_name.toLowerCase().includes(debounced)
        );
      })
      .slice(0, 8);
  }, [menu, debounced]);

  const tableHits = useMemo(() => {
    if (!debounced) return [];
    return tables
      .filter((t) => t.name.toLowerCase().includes(debounced))
      .slice(0, 8)
      .map((table) => {
        const tableOrders = orders.filter(
          (o) =>
            (o.table_id === table.id || o.table_name === table.name) &&
            OPEN_ORDER.has(o.status),
        );
        return { table, tableOrders };
      });
  }, [tables, orders, debounced]);

  const hasResults = menuHits.length > 0 || tableHits.length > 0;
  const showPanel = open && query.trim().length > 0;

  function clearAndClose() {
    setOpen(false);
    setQuery("");
  }

  function goMenuItem(itemId: string) {
    clearAndClose();
    router.push(`/admin/menu?item=${encodeURIComponent(itemId)}`);
  }

  function goOrder(orderId: string, tableId?: string) {
    clearAndClose();
    const qs = new URLSearchParams({ order: orderId });
    if (tableId) qs.set("table", tableId);
    router.push(`/admin/orders?${qs.toString()}`);
  }

  function goBilling(tableId: string) {
    clearAndClose();
    router.push(`/admin/billing?table=${encodeURIComponent(tableId)}`);
  }

  function goTables(tableId: string) {
    clearAndClose();
    router.push(`/admin/tables?table=${encodeURIComponent(tableId)}`);
  }

  function takeOrder(tableId: string) {
    clearAndClose();
    onTakeOrder(tableId);
  }

  function openTableDestination(table: TableHit, tableOrders: OrderHit[]) {
    if (table.status === "FREE") {
      takeOrder(table.id);
      return;
    }
    if (table.status === "BILLING" || tableOrders.some((o) => o.status === "SERVED")) {
      goBilling(table.id);
      return;
    }
    if (tableOrders[0]) {
      goOrder(tableOrders[0].id, table.id);
      return;
    }
    takeOrder(table.id);
  }

  return (
    <div className={`topbar-search admin-global-search${showPanel ? " is-open" : ""}`} ref={rootRef}>
      <span className="material-symbols-outlined" aria-hidden>
        search
      </span>
      <input
        type="search"
        value={query}
        placeholder={placeholder}
        aria-label="Search menu, tables, and orders"
        aria-expanded={showPanel}
        aria-controls="admin-global-search-panel"
        autoComplete="off"
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onFocus={() => {
          setOpen(true);
          ensureCache();
        }}
      />
      {showPanel ? (
        <div
          id="admin-global-search-panel"
          className="admin-search-panel"
          role="listbox"
        >
          {loading && !cacheReady.current ? (
            <p className="admin-search-empty">Loading…</p>
          ) : !hasResults ? (
            <p className="admin-search-empty">No matches for “{query.trim()}”</p>
          ) : (
            <>
              {menuHits.length > 0 ? (
                <section className="admin-search-section">
                  <header>
                    <span className="material-symbols-outlined">restaurant_menu</span>
                    Menu
                  </header>
                  <ul>
                    {menuHits.map((item) => (
                      <li key={item.id}>
                        <button
                          type="button"
                          className="admin-search-row"
                          onClick={() => goMenuItem(item.id)}
                        >
                          <span className="admin-search-main">
                            <strong>{item.name}</strong>
                            <span>
                              {item.category_name}
                              {item.is_favourite ? " · ★" : ""}
                              {item.is_veg ? " · Veg" : " · Non-veg"}
                            </span>
                          </span>
                          <em>₹{item.price}</em>
                        </button>
                      </li>
                    ))}
                  </ul>
                  <Link
                    href="/admin/menu"
                    className="admin-search-more"
                    onClick={clearAndClose}
                  >
                    Open menu page
                  </Link>
                </section>
              ) : null}

              {tableHits.length > 0 ? (
                <section className="admin-search-section">
                  <header>
                    <span className="material-symbols-outlined">table_restaurant</span>
                    Tables & orders
                  </header>
                  <ul>
                    {tableHits.map(({ table, tableOrders }) => {
                      const free = table.status === "FREE";
                      return (
                        <li key={table.id} className="admin-search-table-block">
                          <button
                            type="button"
                            className="admin-search-row"
                            onClick={() => openTableDestination(table, tableOrders)}
                          >
                            <span className="admin-search-main">
                              <strong>{table.name}</strong>
                              <span>
                                {table.seats} seats ·{" "}
                                <span className={`admin-search-status is-${table.status.toLowerCase()}`}>
                                  {table.status === "FREE"
                                    ? "Free"
                                    : table.status === "BILLING"
                                      ? "Billing"
                                      : "Occupied"}
                                </span>
                              </span>
                            </span>
                            <em className="admin-search-action-hint">
                              {free
                                ? "Take order →"
                                : table.status === "BILLING" ||
                                    tableOrders.some((o) => o.status === "SERVED")
                                  ? "Billing →"
                                  : tableOrders.length
                                    ? "Kitchen →"
                                    : "Add order →"}
                            </em>
                          </button>
                          {tableOrders.map((order) => (
                            <button
                              key={order.id}
                              type="button"
                              className="admin-search-order"
                              onClick={() => goOrder(order.id, table.id)}
                            >
                              <span>
                                {order.status} · {formatTime12h(order.placed_at)}
                              </span>
                              <span>
                                {(order.items || [])
                                  .slice(0, 2)
                                  .map((i) => `${i.qty}× ${i.name}`)
                                  .join(" · ") || "Order"}
                              </span>
                            </button>
                          ))}
                          {!free && !tableOrders.length ? (
                            <button
                              type="button"
                              className="admin-search-order"
                              onClick={() => goTables(table.id)}
                            >
                              <span>Open floor plan</span>
                              <span>No open kitchen tickets</span>
                            </button>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                </section>
              ) : null}
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}

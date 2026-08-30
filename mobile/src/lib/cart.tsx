import React, { createContext, useContext, useMemo, useState } from "react";

export type CartLine = {
  menuItemId: string;
  name: string;
  unitPrice: number;
  qty: number;
  note?: string;
};

type CartCtx = {
  tableId: string | null;
  tableName: string | null;
  lines: CartLine[];
  setTable: (id: string, name: string) => void;
  add: (item: Omit<CartLine, "qty">, qty?: number) => void;
  setQty: (menuItemId: string, qty: number) => void;
  clear: () => void;
  total: number;
  count: number;
};

const Ctx = createContext<CartCtx | null>(null);

export function CartProvider({ children }: { children: React.ReactNode }) {
  const [tableId, setTableId] = useState<string | null>(null);
  const [tableName, setTableName] = useState<string | null>(null);
  const [lines, setLines] = useState<CartLine[]>([]);

  const value = useMemo<CartCtx>(
    () => ({
      tableId,
      tableName,
      lines,
      setTable: (id, name) => {
        setTableId(id);
        setTableName(name);
        setLines([]);
      },
      add: (item, qty = 1) => {
        setLines((prev) => {
          const existing = prev.find((l) => l.menuItemId === item.menuItemId);
          if (existing) {
            return prev.map((l) =>
              l.menuItemId === item.menuItemId ? { ...l, qty: l.qty + qty } : l,
            );
          }
          return [...prev, { ...item, qty }];
        });
      },
      setQty: (menuItemId, qty) => {
        setLines((prev) =>
          qty <= 0 ? prev.filter((l) => l.menuItemId !== menuItemId) : prev.map((l) => (l.menuItemId === menuItemId ? { ...l, qty } : l)),
        );
      },
      clear: () => {
        setLines([]);
        setTableId(null);
        setTableName(null);
      },
      total: lines.reduce((s, l) => s + l.unitPrice * l.qty, 0),
      count: lines.reduce((s, l) => s + l.qty, 0),
    }),
    [tableId, tableName, lines],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useCart() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useCart outside provider");
  return ctx;
}

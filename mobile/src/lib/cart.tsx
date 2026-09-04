import React, {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { cartLineKey, type Portion } from "./portions";

export type CartLine = {
  menuItemId: string;
  portion: Portion;
  name: string;
  unitPrice: number;
  qty: number;
  note?: string;
};

type CartState = {
  tableId: string | null;
  tableName: string | null;
  lines: CartLine[];
  orderNote: string;
  total: number;
  count: number;
  /** Fast qty lookup: menuItemId -> total qty across portions */
  qtyById: Record<string, number>;
  /** Fast note lookup: menuItemId -> note from first line with a note */
  noteById: Record<string, string>;
};

type CartActions = {
  setTable: (id: string, name: string, clearLines?: boolean) => void;
  /** Assign table and optionally seed cart with first menu item (atomic). */
  beginOrder: (id: string, name: string, firstItem?: Omit<CartLine, "qty">) => void;
  add: (item: Omit<CartLine, "qty">, qty?: number) => void;
  setQty: (
    menuItemId: string,
    qty: number | ((current: number) => number),
    portion?: Portion,
  ) => void;
  setLineNote: (menuItemId: string, note: string, portion?: Portion) => void;
  setOrderNote: (note: string) => void;
  clear: () => void;
  clearLines: () => void;
};

const StateCtx = createContext<CartState | null>(null);
const ActionsCtx = createContext<CartActions | null>(null);

function derive(lines: CartLine[]) {
  let total = 0;
  let count = 0;
  const qtyById: Record<string, number> = {};
  const noteById: Record<string, string> = {};
  for (const l of lines) {
    total += l.unitPrice * l.qty;
    count += l.qty;
    qtyById[l.menuItemId] = (qtyById[l.menuItemId] || 0) + l.qty;
    if (l.note && !noteById[l.menuItemId]) noteById[l.menuItemId] = l.note;
  }
  return { total, count, qtyById, noteById };
}

function findLineIndex(
  lines: CartLine[],
  menuItemId: string,
  portion: Portion = "FULL",
) {
  const key = cartLineKey(menuItemId, portion);
  return lines.findIndex((l) => cartLineKey(l.menuItemId, l.portion) === key);
}

export function CartProvider({ children }: { children: ReactNode }) {
  const [tableId, setTableId] = useState<string | null>(null);
  const [tableName, setTableName] = useState<string | null>(null);
  const [lines, setLines] = useState<CartLine[]>([]);
  const [orderNote, setOrderNoteState] = useState("");

  const setTable = useCallback((id: string, name: string, clearLines = true) => {
    setTableId(id);
    setTableName(name);
    if (clearLines) {
      setLines([]);
      setOrderNoteState("");
    }
  }, []);

  const beginOrder = useCallback((id: string, name: string, firstItem?: Omit<CartLine, "qty">) => {
    setTableId(id);
    setTableName(name);
    setOrderNoteState("");
    setLines(
      firstItem
        ? [{ ...firstItem, portion: firstItem.portion || "FULL", qty: 1 }]
        : [],
    );
  }, []);

  const add = useCallback((item: Omit<CartLine, "qty">, qty = 1) => {
    const portion = item.portion || "FULL";
    setLines((prev) => {
      const i = findLineIndex(prev, item.menuItemId, portion);
      if (i === -1) return [...prev, { ...item, portion, qty }];
      const next = prev.slice();
      next[i] = { ...next[i], qty: next[i].qty + qty };
      return next;
    });
  }, []);

  const setQty = useCallback(
    (
      menuItemId: string,
      qty: number | ((current: number) => number),
      portion: Portion = "FULL",
    ) => {
      setLines((prev) => {
        // If portion omitted as FULL but only other portions exist, adjust first line for item
        let i = findLineIndex(prev, menuItemId, portion);
        if (i === -1 && portion === "FULL") {
          i = prev.findIndex((l) => l.menuItemId === menuItemId);
        }
        const current = i === -1 ? 0 : prev[i].qty;
        const nextQty = typeof qty === "function" ? qty(current) : qty;
        if (nextQty <= 0) {
          if (i === -1) return prev;
          const dropKey = cartLineKey(prev[i].menuItemId, prev[i].portion);
          return prev.filter((l) => cartLineKey(l.menuItemId, l.portion) !== dropKey);
        }
        if (i === -1) return prev;
        if (prev[i].qty === nextQty) return prev;
        const next = prev.slice();
        next[i] = { ...next[i], qty: nextQty };
        return next;
      });
    },
    [],
  );

  const setLineNote = useCallback(
    (menuItemId: string, note: string, portion: Portion = "FULL") => {
      setLines((prev) => {
        let i = findLineIndex(prev, menuItemId, portion);
        if (i === -1) i = prev.findIndex((l) => l.menuItemId === menuItemId);
        if (i === -1) return prev;
        if ((prev[i].note || "") === note) return prev;
        const next = prev.slice();
        next[i] = { ...next[i], note: note || undefined };
        return next;
      });
    },
    [],
  );

  const setOrderNote = useCallback((note: string) => {
    setOrderNoteState(note);
  }, []);

  const clear = useCallback(() => {
    setLines([]);
    setTableId(null);
    setTableName(null);
    setOrderNoteState("");
  }, []);

  const clearLines = useCallback(() => {
    setLines([]);
    setOrderNoteState("");
  }, []);

  const actions = useMemo<CartActions>(
    () => ({ setTable, beginOrder, add, setQty, setLineNote, setOrderNote, clear, clearLines }),
    [setTable, beginOrder, add, setQty, setLineNote, setOrderNote, clear, clearLines],
  );

  const state = useMemo<CartState>(() => {
    const d = derive(lines);
    return { tableId, tableName, lines, orderNote, ...d };
  }, [tableId, tableName, lines, orderNote]);

  return (
    <ActionsCtx.Provider value={actions}>
      <StateCtx.Provider value={state}>{children}</StateCtx.Provider>
    </ActionsCtx.Provider>
  );
}

export function useCartState() {
  const ctx = useContext(StateCtx);
  if (!ctx) throw new Error("useCartState outside provider");
  return ctx;
}

export function useCartActions() {
  const ctx = useContext(ActionsCtx);
  if (!ctx) throw new Error("useCartActions outside provider");
  return ctx;
}

/** Full cart — prefer useCartState / useCartActions to avoid extra re-renders. */
export function useCart() {
  return { ...useCartState(), ...useCartActions() };
}

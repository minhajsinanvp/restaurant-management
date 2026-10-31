"use client";

/**
 * Promoted items on the POS menu (promote-item.md § Web POS) for Counter and a ticket alike.
 * `GET /catalog/items/promoted/` every 60 s while the screen is visible (and at once when it
 * shows again); its answer overrides each menu item's `promotion`, since the menu itself is kept
 * for minutes. A manager's switch shows on the tile at once and wins over a poll asked before it.
 * Kept in memory across screens, so a switch Counter ↔ ticket shows the same tiles.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError } from "@/lib/apiCore";
import {
  isPromoted,
  pendingPromotion,
  promotePath,
  promotionMap,
  type PromoteResult,
  type PromotedRow,
  type Promotion,
} from "@/lib/menuPromotion";
import { usePolling } from "@/lib/ui/usePolling";

import { api } from "./api";
import { getSession } from "./session";
import type { MenuItem } from "./types";

/** The "Promoted" chip's value (a real category could be called "promoted"). */
export const PROMOTED = "__promoted";
/** How often the POS asks (promote-item.md: staff see a change within about a minute). */
export const PROMOTED_POLL_MS = 60_000;

/** A switch made on this device and when (ms); it wins over a poll asked before then. */
export type LocalPromotion = { promotion: Promotion | null; at: number };

export type PromotedState = {
  /** The last poll's answer; null until one answered (the menu's own `promotion` counts then). */
  polled: ReadonlyMap<string, Promotion> | null;
  local: ReadonlyMap<string, LocalPromotion>;
};

const EMPTY: PromotedState = { polled: null, local: new Map() };

let kept: { key: string; state: PromotedState } | null = null;

function sessionKey(): string {
  const s = getSession();
  return s.token ? `${s.slug || ""}:${s.token}` : "";
}

function keptState(): PromotedState {
  const key = sessionKey();
  return key && kept?.key === key ? kept.state : EMPTY;
}

/** Switch on (until the day end) or off; owner / manager only (others get 403 role_forbidden). */
export function setItemPromoted(itemId: string, promoted: boolean) {
  return api<PromoteResult>(promotePath(itemId), { method: "POST", body: { promoted } });
}

/** The promotion for `item`: this device's switch, else the last poll's answer, else the menu's. */
export function effectivePromotion(
  item: Pick<MenuItem, "id" | "promotion">,
  state: PromotedState,
): Promotion | null {
  const local = state.local.get(item.id);
  if (local) return local.promotion;
  if (state.polled) return state.polled.get(item.id) ?? null;
  return item.promotion ?? null;
}

/** A poll asked at `askedAt` answered `rows`: local switches made after it was asked stay. */
export function mergePromotedPoll(
  state: PromotedState,
  rows: readonly PromotedRow[],
  askedAt: number,
): PromotedState {
  const local = new Map<string, LocalPromotion>();
  for (const [id, change] of state.local) if (change.at > askedAt) local.set(id, change);
  return { polled: promotionMap(rows), local };
}

/** `state` with this device's switch for `itemId` (`undefined` = drop it: back to the poll's). */
export function withLocalPromotion(
  state: PromotedState,
  itemId: string,
  change: LocalPromotion | undefined,
): PromotedState {
  const local = new Map(state.local);
  if (change) local.set(itemId, change);
  else local.delete(itemId);
  return { polled: state.polled, local };
}

export function usePromotedItems(menu: readonly MenuItem[], enabled: boolean) {
  const [state, setState] = useState<PromotedState>(keptState);
  const [now, setNow] = useState(() => Date.now());
  const stateRef = useRef(state);

  useEffect(() => {
    stateRef.current = state;
    const key = sessionKey();
    if (key) kept = { key, state };
  }, [state]);

  usePolling(
    async () => {
      const askedAt = Date.now();
      try {
        const rows = await api<PromotedRow[]>("/catalog/items/promoted/");
        setState((prev) => mergePromotedPoll(prev, Array.isArray(rows) ? rows : [], askedAt));
      } catch {
        // Optional (older API, offline): keep the last answer.
      }
      // Re-checks `ends_at`, so the badges go at the day end even with no answer.
      setNow(Date.now());
    },
    { intervalMs: PROMOTED_POLL_MS, enabled },
  );

  const promotionOf = useCallback(
    (item: Pick<MenuItem, "id" | "promotion">) => effectivePromotion(item, state),
    [state],
  );

  const promotedIds = useMemo(() => {
    const ids = new Set<string>();
    for (const item of menu) {
      if (isPromoted({ is_available: item.is_available, promotion: effectivePromotion(item, state) }, now)) {
        ids.add(item.id);
      }
    }
    return ids;
  }, [menu, state, now]);

  const promotedItems = useMemo(() => menu.filter((m) => promotedIds.has(m.id)), [menu, promotedIds]);

  /**
   * The manager's switch: the tile changes at once, then the server's answer (its times) or the
   * old state back. Resolves to the error text, or null when saved.
   */
  const setPromoted = useCallback(async (itemId: string, next: boolean): Promise<string | null> => {
    const before = stateRef.current.local.get(itemId);
    const at = Date.now();
    setState((prev) => withLocalPromotion(prev, itemId, { promotion: next ? pendingPromotion(at) : null, at }));
    try {
      const res = await setItemPromoted(itemId, next);
      setState((prev) => withLocalPromotion(prev, itemId, { promotion: res.promotion ?? null, at: Date.now() }));
      setNow(Date.now());
      return null;
    } catch (err) {
      setState((prev) => withLocalPromotion(prev, itemId, before));
      return err instanceof ApiError ? err.message : "Could not change Promote. Check the connection and try again.";
    }
  }, []);

  return { promotionOf, promotedIds, promotedItems, setPromoted };
}

/** Test hook. */
export function resetPromotedItems(): void {
  kept = null;
}

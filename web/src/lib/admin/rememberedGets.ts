import { useEffect, useRef } from "react";

/**
 * Short memory of Admin / Superadmin list reads (`api(path, { remember: true })`), so going back
 * to a page you just saw shows its last list at once while a fresh copy loads quietly
 * (docs/v2/types/admin-speed.md).
 *
 * - Memory only: nothing is written to the device, and a reload starts empty.
 * - Every remembered read also asks the server again, unless the copy is under
 *   {@link REMEMBER_FRESH_MS} old (the page re-reading right after that refresh). When the fresh
 *   answer differs, pages using {@link useRememberedRefresh} load again and get it from memory.
 * - A copy older than {@link REMEMBER_MAX_AGE_MS} is dropped: the page waits for the server.
 * - Any write (POST / PATCH / PUT / DELETE / upload) forgets everything, before and after it, so a
 *   page never shows a list older than its own save; a refresh that started before the write is
 *   not stored.
 * - Money lists (bills, payments, day close, reports) don't use it: they always wait for the server.
 */

export const REMEMBER_MAX_AGE_MS = 5 * 60_000;
export const REMEMBER_FRESH_MS = 3_000;

type Entry = { json: string; at: number };

const entries = new Map<string, Entry>();
const inflight = new Map<string, Promise<unknown>>();
const listeners = new Set<() => void>();
/** Bumped by {@link forgetRememberedGets}: answers from before it are not stored. */
let generation = 0;
let refreshing = 0;
let changed = false;

function toJson(value: unknown): string | null {
  try {
    return JSON.stringify(value) ?? null;
  } catch {
    return null;
  }
}

function fetchAndStore<T>(key: string, fetcher: () => Promise<T>): Promise<T> {
  const running = inflight.get(key);
  if (running) return running as Promise<T>;
  const gen = generation;
  const request = fetcher()
    .then((value) => {
      if (gen === generation) {
        const json = toJson(value);
        if (json !== null) {
          const before = entries.get(key);
          entries.set(key, { json, at: Date.now() });
          if (before && before.json !== json) changed = true;
        }
      }
      return value;
    })
    .finally(() => {
      if (inflight.get(key) === request) inflight.delete(key);
    });
  inflight.set(key, request);
  return request;
}

function refreshInBackground<T>(key: string, fetcher: () => Promise<T>) {
  refreshing += 1;
  fetchAndStore(key, fetcher)
    .catch(() => {
      /* keep the remembered copy; the page's next load shows any error */
    })
    .finally(() => {
      refreshing -= 1;
      if (refreshing > 0 || !changed) return;
      changed = false;
      listeners.forEach((fn) => fn());
    });
}

/**
 * The remembered copy of `key` at once (and a quiet refresh), or the server's answer when
 * nothing recent is remembered. Each call gets its own copy, so a page may change what it got.
 */
export function rememberedRead<T>(key: string, fetcher: () => Promise<T>, now = Date.now()): Promise<T> {
  const hit = entries.get(key);
  if (!hit || now - hit.at > REMEMBER_MAX_AGE_MS) {
    if (hit) entries.delete(key);
    return fetchAndStore(key, fetcher);
  }
  if (now - hit.at >= REMEMBER_FRESH_MS) refreshInBackground(key, fetcher);
  return Promise.resolve(JSON.parse(hit.json) as T);
}

/** Drop every remembered list (after a write, or at sign-out). */
export function forgetRememberedGets() {
  generation += 1;
  entries.clear();
  inflight.clear();
  changed = false;
}

/** Run `fn` whenever a quiet refresh brought a different answer. Returns the unsubscribe. */
export function onRememberedChange(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

/** Load the page again when a remembered list it showed was refreshed with a different answer. */
export function useRememberedRefresh(reload: () => unknown) {
  const latest = useRef(reload);
  useEffect(() => {
    latest.current = reload;
  }, [reload]);
  useEffect(
    () =>
      onRememberedChange(() => {
        void latest.current();
      }),
    [],
  );
}

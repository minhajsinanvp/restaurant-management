"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { FullscreenButton } from "@/components/FullscreenButton";
import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PrinterStatusPill } from "@/components/pos/PrinterStatusPill";
import { ShortcutHelp } from "@/components/pos/ShortcutHelp";
import { TokenFinder } from "@/components/pos/TokenFinder";
import { APP_MODULE, hasPlanFeature } from "@/lib/planGates";
import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { loadCache, saveCache } from "@/lib/pos/offline/cache";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import { isMoneyJob, listOutboxJobs } from "@/lib/pos/offline/outbox";
import {
  isTakeawayPendingKey,
  TICKETS_OPENED_EVENT,
  type OpenedTicket,
} from "@/lib/pos/offline/openedTickets";
import { getPendingTable, listPendingTableIds } from "@/lib/pos/offline/pendingTables";
import {
  indexOrders,
  loadFloorView,
  mineFloorRows,
  mineTakeaways,
  myDayText,
  saveFloorView,
  splitActiveOrders,
  type FloorView,
} from "@/lib/pos/floorView";
import { floorJoin } from "@/lib/pos/tableMoves";
import { shopUsesTokens, shownToken, tokenBadgeText, tokenTileParts } from "@/lib/pos/tokens";
import { clearReadyTicket, consumeReadyTicket } from "@/lib/pos/offline/readyTickets";
import { staffLabel } from "@/lib/staffLabel";
import { anyHasTakenBy, staffRefName } from "@/lib/staffRef";
import type { MyDayReport } from "@/lib/admin/staffSales";
import { roleCanBill, savePosHome } from "@/lib/pos/quickBill";
import { clearSession, getSession, setBranchId } from "@/lib/pos/session";
import { usePosSession } from "@/lib/pos/usePosSession";
import type { FloorRow, MenuItem, Order } from "@/lib/pos/types";
import { formatTime, todayYmd } from "@/lib/datetime";
import { rememberTenantLocale } from "@/lib/tenantLocale";
import {
  canUseAdminSurface,
  openAdminFromPos,
} from "@/lib/surfaceHandoff";
import { POS_KEYS, useShortcuts } from "@/lib/ui/shortcuts";
import { usePolling } from "@/lib/ui/usePolling";

/** Floor refresh while visible; paused while the tab is hidden, refreshed on return. */
const FLOOR_POLL_MS = 8000;

/** "My day" chip refresh (staff-sales.md); also reloads each time the floor opens. */
const MY_DAY_POLL_MS = 60000;

type BranchRow = {
  id: string;
  code: string;
  name: string;
  is_default: boolean;
  is_active: boolean;
};

export default function FloorPage() {
  const router = useRouter();
  const [rows, setRows] = useState<FloorRow[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [takeaways, setTakeaways] = useState<Order[]>([]);
  /** Active dine-in orders: who took each table's order (staff-sales.md). */
  const [tableOrders, setTableOrders] = useState<Order[]>([]);
  /** Mine / All switch, remembered per device. */
  const [floorView, setFloorView] = useState<FloorView>("all");
  const [myDay, setMyDay] = useState<MyDayReport | null>(null);
  /** `/reporting/staff/me/` missing (older API) or refused: stop asking. */
  const [myDayOff, setMyDayOff] = useState(false);
  /**
   * The API records who took orders (some order carried `taken_by`, or "my day" loaded).
   * Sticky, so the switch doesn't vanish when the last open order closes. Older API: never set.
   */
  const [recordsWaiter, setRecordsWaiter] = useState(false);
  const [pendingIds, setPendingIds] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [takeawayBusy, setTakeawayBusy] = useState(false);
  const [onDuty, setOnDuty] = useState(false);
  const [shiftBusy, setShiftBusy] = useState(false);
  const [branches, setBranches] = useState<BranchRow[]>([]);
  const [branchId, setBranchIdState] = useState<string>("");
  const [reservations, setReservations] = useState<
    {
      id: string;
      guest_name: string;
      party_size: number;
      starts_at: string;
      hold_until: string | null;
      table_code: string | null;
    }[]
  >([]);
  const session = usePosSession();
  const [moduleDenied, setModuleDenied] = useState(false);
  /** `GET /tenant/settings/` once per visit, for "Token on sync" on queued takeaways. */
  const [tokenPrefs, setTokenPrefs] = useState<{ tokens_enabled?: boolean; waiters_can_bill?: boolean } | null>(
    null,
  );
  /** Enabled plan modules (`/tenant/me/`); null until loaded → Day / Bills stay visible. */
  const [shopFeatures, setShopFeatures] = useState<string[] | null>(null);
  /** Unsynced outbox jobs of this user → confirm before sign-out. */
  const [logoutWarn, setLogoutWarn] = useState<{ total: number; money: number } | null>(
    null,
  );

  useEffect(() => {
    if (!session.ready || !session.token) return;
    let cancelled = false;
    void api<{ features?: string[]; slug?: string; timezone?: string; currency_code?: string }>(
      "/tenant/me/",
    )
      .then((me) => {
        if (cancelled) return;
        rememberTenantLocale(me);
        setShopFeatures(me.features ?? null);
        if (!hasPlanFeature(me.features, APP_MODULE.pos)) {
          clearSession();
          setModuleDenied(true);
        }
      })
      .catch(() => {
        /* keep floor; API errors handled elsewhere */
      });
    return () => {
      cancelled = true;
    };
  }, [session.ready, session.token]);

  useEffect(() => {
    if (!session.ready || !session.token) return;
    let cancelled = false;
    void api<{ tokens_enabled?: boolean; waiters_can_bill?: boolean }>("/tenant/settings/")
      .then((prefs) => {
        if (!cancelled) setTokenPrefs(prefs);
      })
      .catch(() => {
        /* offline: queued takeaways assume the server default (tokens on) */
      });
    return () => {
      cancelled = true;
    };
  }, [session.ready, session.token]);

  const refreshPending = useCallback(async () => {
    const ids = await listPendingTableIds();
    setPendingIds(new Set(ids));
  }, []);

  const pendingTakeawayKeys = useMemo(
    () => [...pendingIds].filter(isTakeawayPendingKey),
    [pendingIds],
  );
  // "Token on sync" on queued takeaways; "Find token" once any open takeaway shows one.
  // Quick bill button (quick-bill.md): only for roles that can bill in this shop.
  const waitersCanBill = tokenPrefs?.waiters_can_bill !== false;
  const pendingTokenText = tokenBadgeText(null, { pending: true, tokensEnabled: shopUsesTokens(tokenPrefs) });
  const takeawaysHaveTokens = useMemo(() => takeaways.some((o) => shownToken(o) !== null), [takeaways]);

  const load = useCallback(async () => {
    try {
      const today = todayYmd();
      const branchList = await api<BranchRow[]>("/branches/").catch(
        () => [] as BranchRow[],
      );
      setBranches(branchList);
      const saved = getSession().branchId;
      const pick =
        branchList.find((b) => b.id === saved)?.id ||
        branchList.find((b) => b.is_default)?.id ||
        branchList[0]?.id ||
        "";
      if (pick) {
        setBranchId(pick);
        setBranchIdState(pick);
      } else {
        setBranchIdState(saved || "");
      }

      // All active orders in one call: takeaways (no table) + who took each table's order.
      const [floor, menu, activeOrders, meShift, resList] = await Promise.all([
        api<FloorRow[]>("/tables/floor/"),
        api<MenuItem[]>("/catalog/items/"),
        api<Order[]>("/orders/?active=1"),
        api<{ id: string } | null>("/shifts/me/").catch(() => null),
        api<
          {
            id: string;
            guest_name: string;
            party_size: number;
            starts_at: string;
            hold_until?: string;
            table_code: string | null;
            status: string;
          }[]
        >(`/tables/reservations/?status=booked&from=${today}&to=${today}`).catch(
          () => [],
        ),
      ]);
      setOnDuty(Boolean(meShift));
      setReservations(
        resList.map((r) => ({
          id: r.id,
          guest_name: r.guest_name,
          party_size: r.party_size,
          starts_at: r.starts_at,
          hold_until: r.hold_until ?? null,
          table_code: r.table_code,
        })),
      );
      setRows(floor);
      const split = splitActiveOrders(activeOrders);
      setTakeaways(split.takeaways);
      setTableOrders(split.tableOrders);
      if (anyHasTakenBy(activeOrders)) setRecordsWaiter(true);
      setLoaded(true);
      await saveCache(menu, floor);
      setError(null);
    } catch (err) {
      if (
        err instanceof ApiError &&
        (err.status === 401 ||
          (err.status === 403 && /invalid token/i.test(err.message)))
      ) {
        router.replace("/pos/login");
        return;
      }
      const cached = await loadCache();
      if (cached?.floor?.length) {
        setRows(cached.floor);
        setLoaded(true);
        setError("Offline — showing cached floor");
      } else {
        setError(err instanceof ApiError ? err.message : "Could not load floor");
      }
    } finally {
      await refreshPending();
    }
  }, [refreshPending, router]);

  async function onBranchChange(nextId: string) {
    setBranchId(nextId);
    setBranchIdState(nextId);
    setNote("Switched shop — loading floor…");
    await load();
  }

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/pos/login");
  }, [router, session.ready, session.token]);

  usePolling(load, {
    intervalMs: FLOOR_POLL_MS,
    enabled: session.ready && !!session.token && !moduleDenied,
  });

  const loadMyDay = useCallback(async () => {
    try {
      const day = await api<MyDayReport>("/reporting/staff/me/");
      setMyDay(day?.row ? day : null);
      if (day?.row) setRecordsWaiter(true);
    } catch (err) {
      // Hidden on any error; an older API (404) or a refusal (403) is not asked again.
      setMyDay(null);
      if (err instanceof ApiError && (err.status === 404 || err.status === 403)) setMyDayOff(true);
    }
  }, []);

  usePolling(loadMyDay, {
    intervalMs: MY_DAY_POLL_MS,
    enabled: session.ready && !!session.token && !moduleDenied && !myDayOff,
  });

  useEffect(() => {
    setFloorView(loadFloorView());
  }, []);

  function chooseFloorView(next: FloorView) {
    setFloorView(next);
    saveFloorView(next);
  }

  useEffect(() => {
    let cancelled = false;
    async function openReady() {
      const ready = await consumeReadyTicket();
      if (cancelled || !ready) return;
      setNote("Synced — opening ticket…");
      void refreshPending();
      router.push(`/pos/ticket/${ready.orderId}`);
    }
    void openReady();

    function onOpened(ev: Event) {
      const tickets = (ev as CustomEvent<OpenedTicket[]>).detail;
      if (!tickets?.length) return;
      const first = tickets[0];
      void clearReadyTicket(first.orderId);
      setNote("Synced — opening ticket…");
      void refreshPending();
      router.push(`/pos/ticket/${first.orderId}`);
    }
    window.addEventListener(TICKETS_OPENED_EVENT, onOpened);
    return () => {
      cancelled = true;
      window.removeEventListener(TICKETS_OPENED_EVENT, onOpened);
    };
  }, [refreshPending, router]);

  function holdForTable(tableCode: string) {
    return reservations.find((r) => r.table_code === tableCode) ?? null;
  }

  function holdStillActive(hold: { hold_until: string | null } | null) {
    if (!hold?.hold_until) return Boolean(hold);
    return new Date(hold.hold_until).getTime() > Date.now();
  }

  async function openTable(row: FloorRow) {
    if (row.table.status === "blocked") return;
    setBusyId(row.table.id);
    setError(null);
    setNote(null);
    try {
      const localPending = await getPendingTable(row.table.id);
      if (localPending) {
        setNote(
          `Table ${row.table.code} already queued offline. Opens ticket when synced.`,
        );
        await refreshPending();
        return;
      }

      if (row.current_order_id) {
        if (typeof navigator !== "undefined" && !navigator.onLine) {
          setError("Reconnect to open an existing ticket");
          return;
        }
        router.push(`/pos/ticket/${row.current_order_id}`);
        return;
      }

      const hold = holdForTable(row.table.code);
      if (row.table.status === "reserved" && holdStillActive(hold)) {
        const until = hold?.hold_until ? formatTime(hold.hold_until, "") : null;
        setError(
          hold
            ? `Reserved for ${hold.guest_name}${until ? ` (hold until ${until})` : ""}. Mark Seated in Admin / Reservations first.`
            : "Table reserved — mark Seated in Reservations before opening a ticket.",
        );
        return;
      }

      const result = await mutateOrQueue<Order>({
        path: "/orders/",
        method: "POST",
        body: { table_id: row.table.id },
        kind: "order.create",
        table_id: row.table.id,
        open_after_sync: true,
      });

      if ("queued" in result && result.queued) {
        await refreshPending();
        setNote(
          result.alreadyQueued
            ? `Table ${row.table.code} already queued — opens ticket when synced.`
            : `Offline — ${row.table.code} held. Ticket opens when synced.`,
        );
        return;
      }
      router.push(`/pos/ticket/${result.data.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open table");
    } finally {
      setBusyId(null);
    }
  }

  async function newTakeaway() {
    if (takeawayBusy) return;
    // Billing roles take takeaways on Quick bill, Takeaway already on (quick-bill.md "Cart").
    if (session.ready && roleCanBill(session.user?.role, waitersCanBill)) {
      router.push("/pos/counter?takeaway=1");
      return;
    }
    setTakeawayBusy(true);
    setError(null);
    setNote(null);
    try {
      const result = await mutateOrQueue<Order>({
        path: "/orders/",
        method: "POST",
        body: { table_label: "Takeaway" },
        kind: "order.create",
        open_after_sync: true,
      });
      if ("queued" in result && result.queued) {
        await refreshPending();
        setNote(
          result.alreadyQueued
            ? "Takeaway already queued — opens when synced."
            : "Offline — takeaway queued. Ticket opens when synced.",
        );
        return;
      }
      router.push(`/pos/ticket/${result.data.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start takeaway");
    } finally {
      setTakeawayBusy(false);
    }
  }

  async function requestLogout() {
    const jobs = await listOutboxJobs().catch(() => []);
    if (jobs.length > 0) {
      setLogoutWarn({
        total: jobs.length,
        money: jobs.filter((j) => isMoneyJob(j.kind)).length,
      });
      return;
    }
    await logout();
  }

  async function logout() {
    setLogoutWarn(null);
    try {
      await api("/auth/logout/", { method: "POST" });
    } catch {
      /* ignore */
    }
    // Queued jobs are kept on the device, scoped to this user; they sync the
    // next time this same user signs in (never under another login).
    clearSession();
    router.replace("/pos/login");
  }

  async function toggleShift() {
    setShiftBusy(true);
    setError(null);
    try {
      if (onDuty) {
        await api("/shifts/clock-out/", { method: "POST", body: {} });
        setOnDuty(false);
        setNote("Clocked out");
      } else {
        await api("/shifts/clock-in/", { method: "POST", body: {} });
        setOnDuty(true);
        setNote("Clocked in");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Shift update failed");
    } finally {
      setShiftBusy(false);
    }
  }

  useShortcuts(
    {
      [POS_KEYS.newTakeaway]: () => void newTakeaway(),
      [POS_KEYS.help]: () => setHelpOpen(true),
      [POS_KEYS.helpAlt]: () => setHelpOpen(true),
    },
    !moduleDenied,
  );

  const userId = session.user?.id ?? null;
  const tableOrdersById = useMemo(() => indexOrders(tableOrders), [tableOrders]);
  // Older API (no `taken_by`, no "my day"): no switch, no filtering, no waiter names.
  const mineOnly = recordsWaiter && floorView === "mine" && !!userId;
  const shownRows = mineOnly ? mineFloorRows(rows, tableOrdersById, userId, pendingIds) : rows;
  const shownTakeaways = mineOnly ? mineTakeaways(takeaways, userId) : takeaways;

  function tableWaiter(row: FloorRow): string | null {
    if (!row.current_order_id) return null;
    return staffRefName(tableOrdersById.get(row.current_order_id)?.taken_by);
  }

  function displayStatus(row: FloorRow): string {
    if (pendingIds.has(row.table.id)) return "pending";
    return row.table.status;
  }

  if (moduleDenied) {
    return (
      <PlanModuleUnavailable product="pos" feature={APP_MODULE.pos} />
    );
  }

  return (
    <div className="app-shell">
      <OfflineBanner />
      {logoutWarn ? (
        <ConfirmSheet
          title="Changes not synced yet"
          confirmLabel="Sign out anyway"
          cancelLabel="Stay signed in"
          onCancel={() => setLogoutWarn(null)}
          onConfirm={() => void logout()}
        >
          <p style={{ marginTop: 0 }}>
            You have <strong>{logoutWarn.total}</strong> change(s) waiting to sync
            {logoutWarn.money > 0 ? (
              <>
                , including <strong>{logoutWarn.money}</strong> bill/payment
                change(s)
              </>
            ) : null}
            .
          </p>
          <p style={{ marginBottom: 0 }}>
            They stay safely on this device, but they will only sync when{" "}
            <strong>you</strong> sign in again here. Best: stay signed in until
            the device is back online and the queue is empty.
          </p>
        </ConfirmSheet>
      ) : null}
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>
              {session.ready ? `${session.slug || "—"} · ${staffLabel(session.user)}` : "…"}
            </span>
          </div>
        </div>
        <div className="topbar-actions">
          {branches.length > 0 ? (
            <label style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
              <span className="muted" style={{ fontSize: "0.85rem" }}>
                Shop
              </span>
              <select
                value={branchId}
                onChange={(e) => void onBranchChange(e.target.value)}
                aria-label="Branch"
              >
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                    {b.is_default ? " (default)" : ""}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <PrinterStatusPill />
          <button
            type="button"
            className={onDuty ? "btn btn-secondary" : "btn btn-primary"}
            disabled={shiftBusy}
            onClick={() => void toggleShift()}
            title={onDuty ? "End shift" : "Start shift"}
          >
            {onDuty ? "Clock out" : "Clock in"}
          </button>
          {session.ready && roleCanBill(session.user?.role, waitersCanBill) ? (
            <Link className="btn btn-secondary" href="/pos/counter" onClick={() => savePosHome("counter")}>
              Quick bill
            </Link>
          ) : null}
          <button
            type="button"
            className="btn btn-primary hide-docked"
            disabled={takeawayBusy}
            onClick={() => void newTakeaway()}
            aria-keyshortcuts="F9"
          >
            New takeaway <span className="kbd-hint" aria-hidden="true">F9</span>
          </button>
          <button type="button" className="btn btn-ghost hide-docked" onClick={() => void load()}>
            Refresh
          </button>
          {session.ready && canUseAdminSurface(session.user?.role) ? (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                const s = getSession();
                if (!s.slug || !s.token || !s.user) return;
                openAdminFromPos({
                  slug: s.slug,
                  token: s.token,
                  user: s.user,
                  branchId: s.branchId,
                });
              }}
              title="Open Admin in a new tab"
            >
              Admin
            </button>
          ) : null}
          {["owner", "manager", "cashier"].includes(session.user?.role || "") &&
          (shopFeatures == null || hasPlanFeature(shopFeatures, "billing.day_close")) ? (
            <Link className="btn btn-ghost" href="/pos/day">
              Day
            </Link>
          ) : null}
          {["owner", "manager", "cashier"].includes(session.user?.role || "") &&
          (shopFeatures == null || hasPlanFeature(shopFeatures, "billing.bills")) ? (
            <Link className="btn btn-ghost" href="/pos/bills">
              Bills
            </Link>
          ) : null}
          <Link className="btn btn-ghost" href="/pos/account">
            Account
          </Link>
          <button type="button" className="btn btn-ghost" onClick={() => void requestLogout()}>
            Sign out
          </button>
          <FullscreenButton />
          <button
            type="button"
            className="btn btn-ghost kbd-only"
            onClick={() => setHelpOpen(true)}
            aria-keyshortcuts="Shift+/ F1"
          >
            Shortcuts <span className="kbd-hint" aria-hidden="true">?</span>
          </button>
        </div>
      </header>
      <main className="main">
        <div className="floor-head">
          <h1
            style={{
              fontFamily: "var(--font-display), sans-serif",
              letterSpacing: "0.04em",
              margin: 0,
            }}
          >
            Floor
          </h1>
          {myDay ? (
            <span className="floor-myday" title="Orders you took today · sales on their bills">
              My day: {myDayText(myDay)}
            </span>
          ) : null}
          {recordsWaiter && userId ? (
            <div className="floor-view" role="group" aria-label="Show tables and takeaways">
              <button
                type="button"
                className={`floor-view__btn${floorView === "mine" ? " is-active" : ""}`}
                aria-pressed={floorView === "mine"}
                onClick={() => chooseFloorView("mine")}
              >
                Mine
              </button>
              <button
                type="button"
                className={`floor-view__btn${floorView === "all" ? " is-active" : ""}`}
                aria-pressed={floorView === "all"}
                onClick={() => chooseFloorView("all")}
              >
                All
              </button>
            </div>
          ) : null}
        </div>
        <p className="muted" style={{ marginTop: "0.35rem" }}>
          {mineOnly
            ? "Showing your tables and takeaways, plus free tables to seat new guests."
            : "Tap free table or start takeaway. Reserved tables need Seated first (hold ±15 min)."}
        </p>
        {error ? (
          <div className="error" style={{ marginTop: "1rem" }}>
            {error}
          </div>
        ) : null}
        {note ? (
          <div
            className="panel"
            style={{ marginTop: "1rem", background: "#dff3ec", color: "var(--mint)" }}
          >
            {note}
          </div>
        ) : null}

        {reservations.length > 0 ? (
          <section style={{ marginTop: "1.1rem" }}>
            <h2
              style={{
                fontFamily: "var(--font-display), sans-serif",
                fontSize: "1.1rem",
                margin: "0 0 0.65rem",
              }}
            >
              Today’s bookings
            </h2>
            <ul className="lines" style={{ margin: 0 }}>
              {reservations.map((r) => (
                <li key={r.id}>
                  <span>
                    <strong>{r.guest_name}</strong>
                    <span className="muted">
                      {" "}
                      · {r.party_size}p · {formatTime(r.starts_at)}
                      {r.hold_until ? ` · hold until ${formatTime(r.hold_until)}` : ""}
                      {r.table_code ? ` · ${r.table_code}` : ""}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {(takeaways.length > 0 || pendingTakeawayKeys.length > 0) ? (
          <section style={{ marginTop: "1.1rem" }}>
            <h2
              style={{
                fontFamily: "var(--font-display), sans-serif",
                fontSize: "1.1rem",
                margin: "0 0 0.65rem",
              }}
            >
              Takeaway
            </h2>
            {takeawaysHaveTokens ? (
              <TokenFinder
                orders={takeaways}
                onOpen={(orderId) => router.push(`/pos/ticket/${orderId}`)}
                lookup={(token) => api<Order[]>(`/orders/?token=${token}`)}
              />
            ) : null}
            {mineOnly && shownTakeaways.length === 0 && pendingTakeawayKeys.length === 0 ? (
              <p className="muted">None of the open takeaways are yours. Switch to All to see them.</p>
            ) : null}
            <div className="floor-grid">
              {pendingTakeawayKeys.map((key) => (
                <div
                  key={key}
                  className="table-tile"
                  data-status="pending"
                  style={{ cursor: "default" }}
                >
                  <div className="code">Takeaway</div>
                  <div style={{ fontWeight: 600 }}>Queued offline</div>
                  {pendingTokenText ? <div className="muted">{pendingTokenText}</div> : null}
                  <div className="status">pending</div>
                </div>
              ))}
              {shownTakeaways.map((o) => {
                // Lead with the token ("#23 · ORD-0091"); the label stays ("Takeaway", "Parcel · Ali").
                const lead = tokenTileParts(o);
                const waiter = staffRefName(o.taken_by);
                return (
                  <button
                    key={o.id}
                    type="button"
                    className="table-tile"
                    data-status="occupied"
                    onClick={() => router.push(`/pos/ticket/${o.id}`)}
                  >
                    {lead.token ? (
                      <>
                        <div className="tile-token">
                          <span className="tile-token__num">{lead.token}</span>
                          <span className="tile-token__order"> · {lead.order}</span>
                        </div>
                        <div className="muted">{o.table_label || "Takeaway"}</div>
                      </>
                    ) : (
                      <>
                        <div className="code">{o.table_label || "Takeaway"}</div>
                        <div className="muted">{o.number}</div>
                      </>
                    )}
                    {waiter ? <div className="tile-waiter">Waiter: {waiter}</div> : null}
                    <div className="status">{o.status}</div>
                  </button>
                );
              })}
            </div>
          </section>
        ) : null}

        <section style={{ marginTop: "1.1rem" }}>
          <h2
            style={{
              fontFamily: "var(--font-display), sans-serif",
              fontSize: "1.1rem",
              margin: "0 0 0.65rem",
            }}
          >
            Tables
          </h2>
          {!loaded && !error ? (
            <p className="muted" role="status">
              Loading floor…
            </p>
          ) : loaded && rows.length === 0 ? (
            <p className="muted">
              No tables set up yet. Start a takeaway, or ask a manager to add tables in Admin → Tables.
            </p>
          ) : mineOnly && shownRows.length === 0 ? (
            <p className="muted">No tables of yours and no free tables. Switch to All to see the rest.</p>
          ) : null}
          <div className="floor-grid">
            {shownRows.map((row) => {
              const status = displayStatus(row);
              const isPending = status === "pending";
              const hold = holdForTable(row.table.code);
              const reservedLocked =
                row.table.status === "reserved" &&
                !row.current_order_id &&
                holdStillActive(hold);
              // Joined by a merge: primary and linked tables open the same ticket.
              const join = floorJoin(row);
              const waiter = tableWaiter(row);
              return (
                <button
                  key={row.table.id}
                  type="button"
                  className="table-tile"
                  data-status={status}
                  disabled={
                    row.table.status === "blocked" || busyId === row.table.id
                  }
                  onClick={() => void openTable(row)}
                  title={
                    reservedLocked && hold
                      ? `Reserved: ${hold.guest_name} — Seat in Admin first`
                      : undefined
                  }
                >
                  <div className="code">{row.table.code}</div>
                  <div className="muted">{row.table.display_name}</div>
                  <div className="muted">{row.table.capacity} seats</div>
                  {join ? (
                    <>
                      <div className="joined" style={{ fontWeight: 600 }}>
                        {join.order}
                      </div>
                      <div className="joined muted">{join.withTables}</div>
                    </>
                  ) : row.current_order_number ? (
                    <div style={{ fontWeight: 600 }}>{row.current_order_number}</div>
                  ) : null}
                  {reservedLocked && hold ? (
                    <div style={{ fontWeight: 600, fontSize: "0.85rem" }}>
                      {hold.guest_name}
                    </div>
                  ) : null}
                  {isPending ? (
                    <div style={{ fontWeight: 600 }}>Queued offline</div>
                  ) : null}
                  {waiter ? <div className="tile-waiter">Waiter: {waiter}</div> : null}
                  <div className="status">{status}</div>
                </button>
              );
            })}
          </div>
        </section>
      </main>
      <div className="pos-dock" role="group" aria-label="Floor actions">
        <button type="button" className="btn btn-ghost" onClick={() => void load()}>
          Refresh
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={takeawayBusy}
          onClick={() => void newTakeaway()}
        >
          New takeaway
        </button>
      </div>
      {helpOpen ? <ShortcutHelp onClose={() => setHelpOpen(false)} /> : null}
    </div>
  );
}

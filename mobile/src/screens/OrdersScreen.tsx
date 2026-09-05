import { useCallback, useMemo, useState } from "react";
import {
  View,
  Text,
  FlatList,
  StyleSheet,
  Pressable,
  ActivityIndicator,
  Animated,
} from "react-native";
import { useNavigation } from "@react-navigation/native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors, space } from "../theme";
import { useLayoutScale } from "../lib/layout";
import { api, clearSession, unwrapList } from "../lib/api";
import { AppRefreshControl } from "../components/AppRefreshControl";
import { BrandLogo } from "../components/BrandLogo";
import { useCartActions } from "../lib/cart";
import { KeyboardSafeSheet } from "../components/KeyboardSafeSheet";
import { AppDialog } from "../components/AppDialog";
import { OrderSentSheet, type OrderSentInfo } from "../components/OrderSentSheet";
import { EmptyPlaceholder } from "../components/EmptyPlaceholder";
import { useFocusPoll } from "../lib/useFocusPoll";
import { useShakeOnTrigger } from "../lib/useShakeOnTrigger";
import {
  DEFAULT_KITCHEN_ALERT_MINUTES,
  formatElapsed,
  formatTime12h,
  isKitchenOverdue,
  isLiveKitchenStatus,
  isLiveTableStatus,
  isWaitingPickup,
  kitchenElapsedEndMs,
  tableElapsedEndMs,
  useNow,
} from "../lib/time";

export type StaffDuty = "FLOOR" | "SERVER";

type Order = {
  id: string;
  table_id?: string;
  table_name?: string;
  status: string;
  note?: string | null;
  placed_at?: string;
  served_at?: string | null;
  follow_up_at?: string | null;
  bill_printed_at?: string | null;
  closed_at?: string | null;
  needs_follow_up?: boolean;
  items?: { name: string; qty: number; note?: string | null }[];
};

type FloorFilter = "ALL" | "OPEN" | "SERVED";

const FLOOR_FILTERS: { key: FloorFilter; label: string }[] = [
  { key: "ALL", label: "All" },
  { key: "OPEN", label: "Open" },
  { key: "SERVED", label: "Served" },
];

function statusLabel(status: string, duty: StaffDuty) {
  if (duty === "SERVER") {
    if (status === "SERVED") return "Served";
    return "Unserved";
  }
  if (status === "SENT" || status === "READY") return "In kitchen";
  if (status === "TAKEN") return "On the way";
  if (status === "SERVED") return "Served";
  return status;
}

function OrderCard({
  item,
  now,
  duty,
  onServed,
  onUnserved,
  onAskGuest,
  onOpenTable,
  onPrintBill,
  canPrintBill,
  busyId,
  alertMinutes,
}: {
  item: Order;
  now: number;
  duty: StaffDuty;
  onServed: (order: Order) => void;
  onUnserved: (order: Order) => void;
  onAskGuest: (order: Order) => void;
  onOpenTable?: (order: Order) => void;
  onPrintBill?: (order: Order) => void;
  canPrintBill?: boolean;
  busyId: string | null;
  alertMinutes: number;
}) {
  const kitchenLive = isLiveKitchenStatus(item.status) || item.status === "TAKEN";
  const tableLive = isLiveTableStatus(item.status);
  const showTableOpen = item.status === "SERVED" || item.status === "PAID";
  const waiting = isWaitingPickup(item.status) || item.status === "TAKEN";
  const isServed = item.status === "SERVED";
  const canAct = duty === "SERVER";
  const busy = busyId === item.id;
  const needsCheck = duty === "FLOOR" && item.status === "SERVED" && !item.follow_up_at;
  const checkedDone = duty === "FLOOR" && item.status === "SERVED" && !!item.follow_up_at;
  const billPrinted = !!item.bill_printed_at;
  const showPrintBill = canPrintBill && checkedDone && !billPrinted && !!onPrintBill;
  const overdue = isKitchenOverdue(item, now, alertMinutes);
  const shakeStyle = useShakeOnTrigger(overdue, true);
  const itemPreview = (item.items || [])
    .slice(0, 4)
    .map((i) => `${i.qty}× ${i.name}`)
    .join(" · ") || "—";
  const moreCount = Math.max(0, (item.items || []).length - 4);

  const body = (
    <>
      <View style={styles.row}>
        <Text style={styles.table}>{item.table_name || "Table"}</Text>
        <Text
          style={[
            styles.status,
            waiting && canAct && styles.statusUnserved,
            isServed && canAct && styles.statusServed,
            overdue && styles.statusOverdue,
          ]}
        >
          {statusLabel(item.status, duty)}
        </Text>
      </View>
      <View style={styles.timeRow}>
        <Text style={styles.placed}>Placed {formatTime12h(item.placed_at)}</Text>
        <Text
          style={[
            styles.elapsed,
            kitchenLive && styles.elapsedLive,
            overdue && styles.elapsedOverdue,
          ]}
        >
          {kitchenLive ? "⏱ " : ""}
          Kitchen {formatElapsed(item.placed_at, kitchenElapsedEndMs(item, now))}
        </Text>
      </View>
      {showTableOpen ? (
        <View style={styles.timeRow}>
          <Text style={styles.placed}>
            {item.served_at ? `Served ${formatTime12h(item.served_at)}` : "Served"}
          </Text>
          <Text style={[styles.elapsed, tableLive && styles.elapsedLive]}>
            {tableLive ? "⏱ " : ""}
            Table {formatElapsed(item.placed_at, tableElapsedEndMs(item, now))}
          </Text>
        </View>
      ) : null}
      <Text style={styles.meta} numberOfLines={3}>
        {itemPreview}
        {moreCount > 0 ? ` · +${moreCount} more` : ""}
      </Text>
      {(item.items || []).some((i) => i.note) || item.note ? (
        <View style={styles.notesBlock}>
          {item.note ? (
            <Text style={styles.tableNote} numberOfLines={3}>
              Table: {item.note}
            </Text>
          ) : null}
          {(item.items || [])
            .filter((i) => i.note)
            .slice(0, 4)
            .map((i, idx) => (
              <Text key={`${item.id}-n-${idx}`} style={styles.itemNoteLine} numberOfLines={2}>
                ** {i.name}: {i.note}
              </Text>
            ))}
        </View>
      ) : null}
      {onOpenTable ? (
        <Text style={styles.tapHint}>Tap to open table</Text>
      ) : null}
    </>
  );

  return (
    <Animated.View
      style={[
        styles.card,
        waiting && canAct && styles.cardUnserved,
        isServed && canAct && styles.cardServed,
        overdue && styles.cardOverdue,
        shakeStyle,
      ]}
    >
      {onOpenTable ? (
        <Pressable onPress={() => onOpenTable(item)} accessibilityRole="button">
          {body}
        </Pressable>
      ) : (
        body
      )}

      {canAct && waiting ? (
        <Pressable
          style={[styles.serveBtn, styles.serveBtnServe, { marginTop: space.md }]}
          disabled={!!busyId}
          onPress={() => onServed(item)}
        >
          {busy ? (
            <ActivityIndicator color={colors.onPrimary} />
          ) : (
            <Text style={styles.serveBtnServeText}>Served</Text>
          )}
        </Pressable>
      ) : null}

      {canAct && isServed ? (
        <Pressable
          style={[styles.serveBtn, styles.serveBtnUnserved, { marginTop: space.md }]}
          disabled={!!busyId}
          onPress={() => onUnserved(item)}
        >
          {busy ? (
            <ActivityIndicator color={colors.onSurface} />
          ) : (
            <Text style={styles.serveBtnUnservedText}>Unserved</Text>
          )}
        </Pressable>
      ) : null}

      {needsCheck ? (
        <Pressable
          style={styles.askGuestBtn}
          disabled={!!busyId}
          onPress={() => onAskGuest(item)}
        >
          <Text style={styles.askGuestBtnText}>Ask guest</Text>
        </Pressable>
      ) : null}

      {checkedDone ? (
        <View style={styles.afterCheckRow}>
          <Text style={styles.checkedNote}>
            {billPrinted
              ? `Bill printed ${formatTime12h(item.bill_printed_at!)}`
              : `Checked ${formatTime12h(item.follow_up_at!)}`}
          </Text>
          {showPrintBill ? (
            <Pressable
              style={styles.printBillBtn}
              disabled={busy}
              onPress={() => onPrintBill!(item)}
            >
              <Text style={styles.printBillBtnText}>{busy ? "Printing…" : "Print bill"}</Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}
    </Animated.View>
  );
}

export function OrdersScreen({
  duty = "FLOOR",
  onLogout,
}: {
  duty?: StaffDuty;
  onLogout?: () => void;
}) {
  const navigation = useNavigation<any>();
  const { beginOrder } = useCartActions();
  const [orders, setOrders] = useState<Order[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [alertMinutes, setAlertMinutes] = useState(DEFAULT_KITCHEN_ALERT_MINUTES);
  const [canPrintBill, setCanPrintBill] = useState(false);
  const [floorFilter, setFloorFilter] = useState<FloorFilter>("ALL");
  const [checkOrder, setCheckOrder] = useState<Order | null>(null);
  const [closeConfirm, setCloseConfirm] = useState(false);
  const [logoutOpen, setLogoutOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [sentInfo, setSentInfo] = useState<OrderSentInfo | null>(null);
  const [sentTableId, setSentTableId] = useState<string | null>(null);
  const [errorDialog, setErrorDialog] = useState<string | null>(null);
  const [noticeDialog, setNoticeDialog] = useState<string | null>(null);
  const insets = useSafeAreaInsets();
  const layout = useLayoutScale();
  const now = useNow(1000);

  const load = useCallback(async (pull = false) => {
    if (pull) setRefreshing(true);
    try {
      const [data, settings] = await Promise.all([
        api("/orders/"),
        api<{ kitchen_alert_minutes?: number; staff_can_print_bill?: boolean }>("/settings").catch(
          () => ({
            kitchen_alert_minutes: DEFAULT_KITCHEN_ALERT_MINUTES,
            staff_can_print_bill: false,
          }),
        ),
      ]);
      setOrders(unwrapList<Order>(data as any));
      const mins = settings.kitchen_alert_minutes;
      if (typeof mins === "number" && mins >= 1) setAlertMinutes(mins);
      setCanPrintBill(Boolean(settings.staff_can_print_bill));
    } catch {
      setOrders([]);
    } finally {
      if (pull) setRefreshing(false);
    }
  }, []);

  useFocusPoll(() => load(false), 4000);

  const logout = useCallback(async () => {
    if (loggingOut || !onLogout) return;
    setLoggingOut(true);
    try {
      await clearSession();
      setLogoutOpen(false);
      onLogout();
    } finally {
      setLoggingOut(false);
    }
  }, [onLogout, loggingOut]);

  const title = duty === "SERVER" ? "Serve" : "Orders";

  const filtered = useMemo(() => {
    const open = orders.filter((o) => !["PAID", "CANCELLED"].includes(o.status));
    if (duty === "FLOOR") {
      if (floorFilter === "SERVED") return open.filter((o) => o.status === "SERVED");
      if (floorFilter === "OPEN") return open.filter((o) => o.status !== "SERVED");
      return open;
    }
    // SERVER board: tickets waiting + served (for Unserved undo)
    return open.filter((o) => ["SENT", "READY", "TAKEN", "SERVED"].includes(o.status));
  }, [orders, duty, floorFilter]);

  const sorted = useMemo(() => {
    const rank = (o: Order) => {
      if (o.status === "SERVED" && !o.follow_up_at) return 0;
      if (isWaitingPickup(o.status)) return 1;
      if (o.status === "TAKEN") return 2;
      if (o.status === "SERVED") return 3;
      return 4;
    };
    return [...filtered].sort((a, b) => rank(a) - rank(b));
  }, [filtered]);

  const pickupCount = useMemo(
    () =>
      orders.filter(
        (o) => isWaitingPickup(o.status) || o.status === "TAKEN",
      ).length,
    [orders],
  );
  const allCount = useMemo(
    () => orders.filter((o) => !["PAID", "CANCELLED"].includes(o.status)).length,
    [orders],
  );
  const activeCount = useMemo(
    () => orders.filter((o) => !["PAID", "CANCELLED", "SERVED"].includes(o.status)).length,
    [orders],
  );
  const servedCount = useMemo(
    () => orders.filter((o) => o.status === "SERVED").length,
    [orders],
  );

  const setStatus = useCallback(async (order: Order, status: string) => {
    setBusyId(order.id);
    try {
      await api(`/orders/${order.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      await load(false);
    } catch (e) {
      setErrorDialog(e instanceof Error ? e.message : "Could not update status");
    } finally {
      setBusyId(null);
    }
  }, [load]);

  const printBill = useCallback(async (order: Order) => {
    if (!order.table_id) {
      setErrorDialog("This order has no table.");
      return;
    }
    setBusyId(order.id);
    try {
      const res = await api<{ total?: number; printer_name?: string }>("/billing/print-bill", {
        method: "POST",
        body: JSON.stringify({ table_id: order.table_id }),
      });
      const total =
        typeof res.total === "number" ? `₹${res.total.toLocaleString("en-IN")}` : "Bill";
      const printer = res.printer_name ? res.printer_name : "printer";
      setNoticeDialog(`${total} queued to ${printer}.`);
      await load(false);
    } catch (e) {
      setErrorDialog(e instanceof Error ? e.message : "Could not print bill");
    } finally {
      setBusyId(null);
    }
  }, [load]);

  const markChecked = useCallback(async (order: Order) => {
    setBusyId(order.id);
    try {
      await api(`/orders/${order.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ follow_up_done: true }),
      });
      setCheckOrder(null);
      setCloseConfirm(false);
      await load(false);
    } catch (e) {
      setErrorDialog(e instanceof Error ? e.message : "Could not save check");
    } finally {
      setBusyId(null);
    }
  }, [load]);

  const openTable = useCallback(
    (order: Order) => {
      if (!order.table_id) return;
      beginOrder(order.table_id, order.table_name || "Table");
      navigation.navigate("TableDetail", {
        tableId: order.table_id,
        tableName: order.table_name || "Table",
        status: order.status === "SERVED" ? "BILLING" : "OCCUPIED",
      });
    },
    [beginOrder, navigation],
  );

  const openReorder = useCallback(
    (order: Order) => {
      if (!order.table_id) return;
      beginOrder(order.table_id, order.table_name || "Table");
      setCheckOrder(null);
      navigation.navigate("OrderMenu");
    },
    [beginOrder, navigation],
  );

  const addMoreFromSent = useCallback(() => {
    if (!sentInfo || !sentTableId) {
      setSentInfo(null);
      navigation.navigate("Tabs", { screen: "Tables" });
      return;
    }
    beginOrder(sentTableId, sentInfo.tableName);
    setSentInfo(null);
    setSentTableId(null);
    navigation.navigate("OrderMenu");
  }, [sentInfo, sentTableId, beginOrder, navigation]);

  const backToTables = useCallback(() => {
    setSentInfo(null);
    setSentTableId(null);
    navigation.navigate("Tabs", { screen: "Tables" });
  }, [navigation]);

  const subtitle =
    duty === "SERVER"
      ? `${pickupCount} unserved · ${servedCount} served`
      : floorFilter === "OPEN"
        ? `${activeCount} open`
        : floorFilter === "SERVED"
          ? `${servedCount} served`
          : `${allCount} orders`;

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={[styles.header, { minHeight: layout.tapLg, paddingHorizontal: layout.margin }]}>
        <BrandLogo size={36} style={styles.logo} />
        <View style={{ flex: 1 }}>
          <Text style={[styles.title, { fontSize: layout.title }]}>{title}</Text>
          <Text style={styles.subtitle}>{subtitle}</Text>
        </View>
        {duty === "SERVER" && onLogout ? (
          <Pressable style={styles.logoutBtn} onPress={() => setLogoutOpen(true)} hitSlop={8}>
            <Text style={styles.logout}>Logout</Text>
          </Pressable>
        ) : null}
      </View>

      {duty === "FLOOR" ? (
        <View style={styles.filters}>
          {FLOOR_FILTERS.map((f, i) => {
            const active = floorFilter === f.key;
            const count =
              f.key === "ALL" ? allCount : f.key === "OPEN" ? activeCount : servedCount;
            return (
              <Pressable
                key={f.key}
                onPress={() => setFloorFilter(f.key)}
                style={[
                  styles.chip,
                  i < FLOOR_FILTERS.length - 1 && styles.chipGap,
                  active && styles.chipActive,
                ]}
              >
                <Text style={[styles.chipText, active && styles.chipTextActive]}>
                  {f.label} ({count})
                </Text>
              </Pressable>
            );
          })}
        </View>
      ) : null}

      {duty === "SERVER" && pickupCount > 0 ? (
        <View style={styles.dueBanner}>
          <Text style={styles.dueBannerText}>
            {pickupCount} unserved — tap Served when at the table
          </Text>
        </View>
      ) : null}

      <FlatList
        data={sorted}
        keyExtractor={(o) => o.id}
        contentContainerStyle={{
          padding: space.margin,
          gap: space.list,
          paddingBottom: 100,
          flexGrow: 1,
        }}
        refreshControl={<AppRefreshControl refreshing={refreshing} onRefresh={() => load(true)} />}
        ListEmptyComponent={
          duty === "SERVER" ? (
            <EmptyPlaceholder
              icon="tray-full"
              title="Nothing to serve"
              subtitle="Orders show here after floor sends them to the kitchen."
            />
          ) : floorFilter === "SERVED" ? (
            <EmptyPlaceholder
              icon="check-circle-outline"
              title="No served orders"
              subtitle="Orders marked served will show in this filter."
            />
          ) : floorFilter === "OPEN" ? (
            <EmptyPlaceholder
              icon="clock-outline"
              title="No open orders"
              subtitle="Open a table from Floor Plan to take an order."
            />
          ) : (
            <EmptyPlaceholder
              icon="clipboard-text-outline"
              title="No orders yet"
              subtitle="Open a table from Floor Plan to take an order."
            />
          )
        }
        renderItem={({ item }) => (
          <OrderCard
            item={item}
            now={now}
            duty={duty}
            busyId={busyId}
            alertMinutes={alertMinutes}
            canPrintBill={canPrintBill}
            onServed={(o) => setStatus(o, "SERVED")}
            onUnserved={(o) => setStatus(o, "SENT")}
            onAskGuest={setCheckOrder}
            onOpenTable={duty === "FLOOR" ? openTable : undefined}
            onPrintBill={canPrintBill ? printBill : undefined}
          />
        )}
        extraData={{ now, busyId, floorFilter, duty, alertMinutes, canPrintBill }}
      />

      <KeyboardSafeSheet visible={!!checkOrder && !closeConfirm} onClose={() => setCheckOrder(null)}>
        <Text style={styles.modalTitle}>
          Ask guest · {checkOrder?.table_name || "Table"}
        </Text>
        <Text style={styles.modalHint}>
          Check if food is OK. If they want more, open the menu. If not, mark All OK or close.
          {canPrintBill
            ? " After close, Print bill shows on the order in the list."
            : ""}
        </Text>
        <Pressable
          style={[styles.checkBtn, styles.checkBtnPrimary, { marginBottom: space.sm }]}
          onPress={() => checkOrder && openReorder(checkOrder)}
        >
          <Text style={styles.checkBtnPrimaryText}>Add more items</Text>
        </Pressable>
        <Pressable
          style={[styles.checkBtn, styles.checkBtnGhost, { marginBottom: space.sm }]}
          disabled={!!busyId}
          onPress={() => checkOrder && markChecked(checkOrder)}
        >
          <Text style={styles.checkBtnGhostText}>All OK — no more order</Text>
        </Pressable>
        <Pressable
          style={[styles.checkBtn, styles.checkBtnDanger]}
          onPress={() => setCloseConfirm(true)}
        >
          <Text style={styles.checkBtnDangerText}>Close order</Text>
        </Pressable>
      </KeyboardSafeSheet>

      <AppDialog
        visible={closeConfirm && !!checkOrder}
        title="Close this order?"
        message={`Mark guest check done for ${checkOrder?.table_name || "this table"}. Bill stays open until payment.${
          canPrintBill ? " Use Print bill on the order card after close." : ""
        }`}
        onClose={() => setCloseConfirm(false)}
        secondaryLabel="Cancel"
        onSecondary={() => setCloseConfirm(false)}
        primaryLabel={busyId ? "Closing…" : "Close order"}
        onPrimary={() => checkOrder && markChecked(checkOrder)}
        tone="danger"
      />

      <OrderSentSheet
        visible={!!sentInfo}
        order={sentInfo}
        onBackToTables={backToTables}
        onAddMore={addMoreFromSent}
      />
      <AppDialog
        visible={!!noticeDialog}
        title="Bill print"
        message={noticeDialog || ""}
        onClose={() => setNoticeDialog(null)}
      />
      <AppDialog
        visible={!!errorDialog}
        title="Something went wrong"
        message={errorDialog || ""}
        onClose={() => setErrorDialog(null)}
      />
      <AppDialog
        visible={logoutOpen}
        title="Log out?"
        message="You will need your PIN to sign in again."
        onClose={() => { if (!loggingOut) setLogoutOpen(false); }}
        secondaryLabel="Cancel"
        onSecondary={() => { if (!loggingOut) setLogoutOpen(false); }}
        primaryLabel={loggingOut ? "Logging out…" : "Log out"}
        onPrimary={logout}
        tone="danger"
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  header: {
    minHeight: space.tap, paddingHorizontal: space.margin, paddingVertical: space.sm,
    flexDirection: "row", alignItems: "center", gap: space.sm,
  },
  logo: {
    marginRight: 0,
  },
  title: { color: colors.primary, fontSize: 20, fontWeight: "700" },
  subtitle: { color: colors.onSurfaceVariant, fontSize: 12, marginTop: 2 },
  logoutBtn: { height: space.tap, justifyContent: "center", paddingLeft: space.md },
  logout: { color: colors.onSurfaceVariant, fontWeight: "600" },
  filters: {
    flexDirection: "row",
    flexWrap: "wrap",
    paddingHorizontal: space.margin,
    marginTop: space.sm,
    marginBottom: space.sm,
    paddingTop: space.sm,
  },
  chip: {
    minHeight: space.tap,
    paddingHorizontal: space.lg,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: colors.outlineVariant,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: space.sm,
    paddingVertical: space.sm,
  },
  chipGap: { marginRight: space.md },
  chipActive: { borderColor: colors.primary, backgroundColor: "rgba(227,194,142,0.1)" },
  chipText: { color: colors.onSurfaceVariant, fontWeight: "700", fontSize: 15 },
  chipTextActive: { color: colors.primary },
  dueBanner: {
    marginHorizontal: space.margin,
    marginBottom: space.sm,
    paddingVertical: space.sm,
    paddingHorizontal: space.md,
    borderRadius: space.radius,
    backgroundColor: colors.primaryContainer,
  },
  dueBannerText: { color: colors.onPrimaryContainer, fontWeight: "700", fontSize: 13 },
  card: {
    backgroundColor: colors.surfaceLow, borderRadius: space.radius, padding: space.lg,
    borderWidth: 1, borderColor: colors.outlineVariant,
  },
  cardUnserved: {
    borderColor: colors.primary,
    borderWidth: 2,
    backgroundColor: colors.surfaceContainer,
  },
  cardServed: {
    borderColor: colors.success,
    borderWidth: 2,
    backgroundColor: colors.surfaceLow,
  },
  cardOverdue: {
    borderColor: colors.error,
    borderWidth: 2,
  },
  row: { flexDirection: "row", justifyContent: "space-between", marginBottom: space.xs, gap: space.sm },
  table: { color: colors.onSurface, fontSize: 18, fontWeight: "700", flexShrink: 1 },
  status: {
    color: colors.primary, fontWeight: "700", fontSize: 12,
    textTransform: "uppercase", textAlign: "right", maxWidth: "48%",
  },
  statusUnserved: { color: colors.primary, fontSize: 12, fontWeight: "800" },
  statusServed: { color: colors.success, fontSize: 12, fontWeight: "800" },
  statusOverdue: { color: colors.error },
  timeRow: {
    flexDirection: "row", justifyContent: "space-between", alignItems: "center",
    marginBottom: space.sm, gap: space.sm,
  },
  placed: { color: colors.onSurfaceVariant, fontSize: 12, flexShrink: 1 },
  elapsed: {
    color: colors.onSurfaceVariant, fontSize: 14, fontWeight: "700",
    fontVariant: ["tabular-nums"],
  },
  elapsedLive: { color: colors.primary },
  elapsedOverdue: { color: colors.error },
  meta: { color: colors.onSurfaceVariant, fontSize: 13 },
  notesBlock: {
    marginTop: space.sm,
    paddingTop: space.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.outlineVariant,
    gap: 4,
  },
  tableNote: { color: colors.primary, fontSize: 13, fontWeight: "700" },
  itemNoteLine: { color: colors.primary, fontSize: 12, fontWeight: "600" },
  tapHint: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "600",
    marginTop: space.sm,
  },
  modalTitle: { color: colors.onSurface, fontSize: 20, fontWeight: "800", marginBottom: space.sm },
  modalHint: { color: colors.onSurfaceVariant, fontSize: 13, lineHeight: 18, marginBottom: space.lg },
  serveActions: { flexDirection: "row", gap: space.sm, marginTop: space.md },
  serveBtn: {
    flex: 1, minHeight: 52, borderRadius: space.radius,
    alignItems: "center", justifyContent: "center",
  },
  serveBtnTake: { backgroundColor: colors.primary },
  serveBtnTakeText: { color: colors.onPrimary, fontWeight: "800", fontSize: 17 },
  serveBtnServe: { backgroundColor: colors.success },
  serveBtnServeText: { color: colors.onSuccess, fontWeight: "800", fontSize: 17 },
  serveBtnUnserved: {
    backgroundColor: colors.surfaceHigh,
    borderWidth: 1,
    borderColor: colors.outline,
  },
  serveBtnUnservedText: { color: colors.onSurfaceVariant, fontWeight: "800", fontSize: 17 },
  askGuestBtn: {
    marginTop: space.md,
    minHeight: space.tap,
    borderRadius: space.radius,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.primaryContainer,
  },
  askGuestBtnText: { color: colors.onPrimaryContainer, fontWeight: "800", fontSize: 15 },
  afterCheckRow: {
    marginTop: space.md,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: space.sm,
    flexWrap: "wrap",
  },
  checkedNote: {
    color: colors.onSurfaceVariant,
    fontSize: 12,
    fontWeight: "600",
    flexShrink: 1,
  },
  printBillBtn: {
    minHeight: 40,
    paddingHorizontal: space.md,
    borderRadius: space.radius,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.primary,
  },
  printBillBtnText: { color: colors.onPrimary, fontWeight: "800", fontSize: 13 },
  checkBtn: {
    minHeight: space.tap,
    borderRadius: space.radius,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: space.sm,
  },
  checkBtnGhost: {
    borderWidth: 1,
    borderColor: colors.outlineVariant,
    backgroundColor: colors.surfaceLow,
  },
  checkBtnGhostText: { color: colors.onSurface, fontWeight: "700", fontSize: 14 },
  checkBtnPrimary: { backgroundColor: colors.primary },
  checkBtnPrimaryText: { color: colors.onPrimary, fontWeight: "700", fontSize: 14 },
  checkBtnDanger: {
    borderWidth: 1,
    borderColor: colors.errorContainer,
    backgroundColor: colors.errorContainer,
  },
  checkBtnDangerText: { color: colors.onErrorContainer, fontWeight: "700", fontSize: 14 },
});

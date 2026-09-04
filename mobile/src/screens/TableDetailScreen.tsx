import { useCallback, useMemo, useState } from "react";
import { View, Text, Pressable, StyleSheet, FlatList } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors, space } from "../theme";
import { api, unwrapList } from "../lib/api";
import { useCartActions } from "../lib/cart";
import { useLayoutScale } from "../lib/layout";
import { AppRefreshControl } from "../components/AppRefreshControl";
import { EmptyPlaceholder } from "../components/EmptyPlaceholder";
import { useFocusPoll } from "../lib/useFocusPoll";
import {
  formatElapsed,
  formatTime12h,
  isLiveKitchenStatus,
  kitchenElapsedEndMs,
  useNow,
} from "../lib/time";

type TableDetail = {
  id?: string;
  name?: string;
  seats?: number;
  status?: string;
};

type OrderItem = { name: string; qty: number; note?: string | null; unit_price?: number };

type Order = {
  id: string;
  table_id?: string;
  status: string;
  placed_at?: string;
  served_at?: string | null;
  note?: string | null;
  items?: OrderItem[];
};

function statusLabel(status: string) {
  if (status === "SENT" || status === "OPEN") return "In kitchen";
  if (status === "READY") return "At pass";
  if (status === "TAKEN") return "On the way";
  if (status === "SERVED") return "Served";
  return status;
}

export function TableDetailScreen({ navigation, route }: { navigation: any; route: any }) {
  const params = route.params ?? {};
  const tableId: string = params.tableId;
  const [detail, setDetail] = useState<TableDetail>({
    id: params.tableId,
    name: params.tableName,
    seats: params.seats,
    status: params.status,
  });
  const [orders, setOrders] = useState<Order[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const { setTable } = useCartActions();
  const insets = useSafeAreaInsets();
  const layout = useLayoutScale();
  const now = useNow(1000);

  const load = useCallback(
    async (pull = false) => {
      if (!tableId) return;
      if (pull) setRefreshing(true);
      try {
        const [tableData, orderData] = await Promise.all([
          api(`/tables/${tableId}/`) as Promise<TableDetail>,
          api("/orders/"),
        ]);
        setDetail({
          id: tableData.id ?? tableId,
          name: tableData.name ?? params.tableName,
          seats: tableData.seats ?? params.seats,
          status: tableData.status ?? params.status,
        });
        const all = unwrapList<Order>(orderData as any);
        setOrders(
          all.filter(
            (o) =>
              o.table_id === tableId && !["PAID", "CANCELLED"].includes(o.status),
          ),
        );
      } catch {
        // keep last known
      } finally {
        if (pull) setRefreshing(false);
      }
    },
    [tableId, params.tableName, params.seats, params.status],
  );

  useFocusPoll(() => load(false), 4000);

  const occupied = (detail.status || "") !== "FREE";
  const tableName = detail.name || params.tableName || "Table";
  const status = detail.status || params.status || "—";
  const seats = detail.seats ?? params.seats;

  const sorted = useMemo(() => {
    return [...orders].sort((a, b) => {
      const ta = a.placed_at ? new Date(a.placed_at).getTime() : 0;
      const tb = b.placed_at ? new Date(b.placed_at).getTime() : 0;
      return tb - ta;
    });
  }, [orders]);

  const itemCount = useMemo(
    () => orders.reduce((n, o) => n + (o.items || []).reduce((a, i) => a + i.qty, 0), 0),
    [orders],
  );

  const addItems = useCallback(() => {
    setTable(tableId, tableName, true);
    navigation.navigate("OrderMenu");
  }, [navigation, setTable, tableId, tableName]);

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={[styles.header, { height: layout.tapLg, paddingHorizontal: layout.margin }]}>
        <Pressable
          style={[styles.iconBtn, { width: layout.tap, height: layout.tap }]}
          onPress={() => navigation.goBack()}
          hitSlop={space.hitSlop}
        >
          <Text style={[styles.back, { fontSize: layout.backGlyph }]}>←</Text>
        </Pressable>
        <Text style={[styles.title, { fontSize: layout.title }]}>{tableName}</Text>
        <View style={[styles.badge, occupied ? styles.badgeOcc : styles.badgeFree]}>
          <Text style={[styles.badgeText, occupied ? styles.badgeTextOcc : styles.badgeTextFree]}>
            {status === "BILLING" ? "Bill" : occupied ? "Busy" : "Free"}
          </Text>
        </View>
      </View>

      <View style={styles.stats}>
        <View style={styles.stat}>
          <Text style={styles.statLabel}>SEATS</Text>
          <Text style={styles.statValue}>{seats ?? "—"}</Text>
        </View>
        <View style={styles.stat}>
          <Text style={styles.statLabel}>STATUS</Text>
          <Text style={styles.statValueSmall}>
            {status === "BILLING" ? "Bill" : occupied ? "Busy" : "Free"}
          </Text>
        </View>
        <View style={styles.stat}>
          <Text style={styles.statLabel}>ITEMS</Text>
          <Text style={styles.statValue}>{itemCount}</Text>
        </View>
      </View>

      <Text style={styles.sectionTitle}>Orders on this table</Text>

      <FlatList
        data={sorted}
        keyExtractor={(o) => o.id}
        contentContainerStyle={styles.list}
        refreshControl={<AppRefreshControl refreshing={refreshing} onRefresh={() => load(true)} />}
        ListEmptyComponent={
          <EmptyPlaceholder
            icon="clipboard-text-outline"
            title="No open orders"
            subtitle="Tap Add items to take the first order for this table."
          />
        }
        renderItem={({ item }) => {
          const kitchenLive = isLiveKitchenStatus(item.status) || item.status === "TAKEN";
          return (
            <View style={styles.card}>
              <View style={styles.cardHead}>
                <Text style={styles.cardStatus}>{statusLabel(item.status)}</Text>
                <Text style={styles.cardTime}>
                  {formatTime12h(item.placed_at)}
                  {kitchenLive
                    ? ` · ${formatElapsed(item.placed_at, kitchenElapsedEndMs(item, now))}`
                    : ""}
                </Text>
              </View>
              {(item.items || []).map((line, idx) => (
                <View key={`${item.id}-${idx}`} style={styles.line}>
                  <Text style={styles.lineQty}>{line.qty}×</Text>
                  <View style={{ flex: 1 }}>
                    <Text style={styles.lineName}>{line.name}</Text>
                    {line.note ? <Text style={styles.lineNote}>{line.note}</Text> : null}
                  </View>
                </View>
              ))}
              {item.note ? <Text style={styles.orderNote}>Note: {item.note}</Text> : null}
            </View>
          );
        }}
      />

      <View style={[styles.footer, { paddingBottom: Math.max(insets.bottom, 20) }]}>
        <Pressable style={[styles.cta, { minHeight: layout.tapLg }]} onPress={addItems}>
          <Text style={[styles.ctaText, { fontSize: layout.body + 2 }]}>+ Add items</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  header: {
    height: space.tap,
    paddingHorizontal: space.margin,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  iconBtn: {
    width: space.tap,
    height: space.tap,
    alignItems: "center",
    justifyContent: "center",
  },
  back: { color: colors.primary, fontSize: 22 },
  title: {
    color: colors.onSurface,
    fontSize: 20,
    fontWeight: "700",
    flex: 1,
    textAlign: "center",
  },
  badge: { paddingHorizontal: 6, paddingVertical: 2, borderRadius: 4 },
  badgeOcc: { backgroundColor: colors.errorContainer },
  badgeFree: { backgroundColor: colors.tertiaryContainer },
  badgeText: {
    fontWeight: "700",
    fontSize: 9,
    letterSpacing: 0.4,
    textTransform: "uppercase",
  },
  badgeTextOcc: { color: colors.onErrorContainer },
  badgeTextFree: { color: colors.onTertiaryContainer },
  stats: {
    marginHorizontal: space.margin,
    marginTop: space.sm,
    marginBottom: space.md,
    backgroundColor: colors.surfaceLow,
    borderRadius: space.radius,
    borderWidth: 1,
    borderColor: colors.outlineVariant,
    flexDirection: "row",
    paddingVertical: space.lg,
  },
  stat: { flex: 1, alignItems: "center", gap: space.xs },
  statLabel: {
    color: colors.onSurfaceVariant,
    fontSize: 11,
    fontWeight: "700",
    letterSpacing: 0.8,
  },
  statValue: { color: colors.onSurface, fontSize: 28, fontWeight: "700" },
  statValueSmall: { color: colors.onSurface, fontSize: 16, fontWeight: "700" },
  sectionTitle: {
    marginHorizontal: space.margin,
    marginBottom: space.sm,
    color: colors.onSurfaceVariant,
    fontWeight: "700",
    fontSize: 13,
    letterSpacing: 0.4,
    textTransform: "uppercase",
  },
  list: {
    paddingHorizontal: space.margin,
    paddingBottom: space.xl,
    gap: space.list,
    flexGrow: 1,
  },
  card: {
    backgroundColor: colors.surfaceLow,
    borderRadius: space.radius,
    padding: space.lg,
    borderWidth: 1,
    borderColor: colors.outlineVariant,
    gap: space.sm,
  },
  cardHead: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: space.xs,
    gap: space.sm,
  },
  cardStatus: {
    color: colors.primary,
    fontWeight: "800",
    fontSize: 12,
    textTransform: "uppercase",
  },
  cardTime: { color: colors.onSurfaceVariant, fontSize: 12, flexShrink: 1 },
  line: { flexDirection: "row", gap: space.md, alignItems: "flex-start" },
  lineQty: { color: colors.primary, fontWeight: "800", fontSize: 16, minWidth: 28 },
  lineName: { color: colors.onSurface, fontWeight: "600", fontSize: 15 },
  lineNote: {
    color: colors.onSurfaceVariant,
    fontSize: 12,
    marginTop: 2,
    fontStyle: "italic",
  },
  orderNote: {
    marginTop: space.xs,
    color: colors.primary,
    fontSize: 13,
    fontWeight: "650",
  },
  footer: {
    paddingHorizontal: space.margin,
    paddingTop: space.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.outlineVariant,
  },
  cta: {
    height: space.tap,
    backgroundColor: colors.primary,
    borderRadius: space.radius,
    alignItems: "center",
    justifyContent: "center",
  },
  ctaText: { color: colors.onPrimary, fontWeight: "800", fontSize: 15 },
});

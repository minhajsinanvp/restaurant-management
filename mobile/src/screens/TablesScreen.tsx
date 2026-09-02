import React, { memo, useCallback, useMemo, useState } from "react";
import { View, Text, Pressable, StyleSheet, FlatList, ListRenderItem } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors, space } from "../theme";
import { api, clearSession, unwrapList } from "../lib/api";
import { useCartActions } from "../lib/cart";
import { AppRefreshControl } from "../components/AppRefreshControl";
import { AppDialog } from "../components/AppDialog";
import { useFocusPoll } from "../lib/useFocusPoll";

type Table = { id: string; name: string; seats: number; zone: string | null; status: string };
type Filter = "ALL" | "FREE" | "OCCUPIED";

const STATUS_STYLES = {
  FREE: { bg: colors.tertiaryContainer, fg: colors.onTertiaryContainer, label: "Free" },
  BILLING: { bg: colors.errorContainer, fg: colors.onErrorContainer, label: "Check" },
  OCCUPIED: { bg: colors.primaryContainer, fg: colors.onPrimaryContainer, label: "Busy" },
} as const;

function statusInfo(status: string) {
  if (status === "FREE") return STATUS_STYLES.FREE;
  if (status === "BILLING") return STATUS_STYLES.BILLING;
  return STATUS_STYLES.OCCUPIED;
}

const TableTile = memo(function TableTile({
  item,
  onPress,
  style,
}: {
  item: Table;
  onPress: (item: Table) => void;
  style?: object;
}) {
  const st = statusInfo(item.status);
  const isCheck = item.status === "BILLING";
  return (
    <Pressable style={[styles.tile, isCheck && styles.tileCheck, style]} onPress={() => onPress(item)}>
      <View style={styles.tileTop}>
        <Text style={styles.tileName}>{item.name}</Text>
        <View style={[styles.badge, { backgroundColor: st.bg }]}>
          <Text style={[styles.badgeText, { color: st.fg }]}>{st.label}</Text>
        </View>
      </View>
      <Text style={[styles.tileMeta, item.status !== "FREE" && (isCheck ? styles.metaCheck : styles.metaBusy)]}>
        {item.status === "FREE" ? "--" : `${item.seats} seats`}
      </Text>
    </Pressable>
  );
});

const FILTERS: { key: Filter; label: string }[] = [
  { key: "ALL", label: "All" },
  { key: "FREE", label: "Free" },
  { key: "OCCUPIED", label: "Busy" },
];

export function TablesScreen({
  navigation,
  onLogout,
}: {
  navigation: any;
  onLogout: () => void;
}) {
  const [tables, setTables] = useState<Table[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [filter, setFilter] = useState<Filter>("ALL");
  const [logoutOpen, setLogoutOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const { setTable } = useCartActions();
  const insets = useSafeAreaInsets();

  const load = useCallback(async (pull = false) => {
    if (pull) setRefreshing(true);
    try {
      const data = await api("/tables/");
      setTables(unwrapList<Table>(data as any));
    } finally {
      if (pull) setRefreshing(false);
    }
  }, []);

  useFocusPoll(() => load(false), 4000);

  const filtered = useMemo(() => {
    if (filter === "FREE") return tables.filter((t) => t.status === "FREE");
    if (filter === "OCCUPIED") return tables.filter((t) => t.status !== "FREE");
    return tables;
  }, [tables, filter]);

  const openTable = useCallback(
    (item: Table) => {
      setTable(item.id, item.name);
      if (item.status === "FREE") {
        navigation.navigate("OrderMenu");
      } else {
        navigation.navigate("TableDetail", {
          tableId: item.id,
          tableName: item.name,
          status: item.status,
          seats: item.seats,
        });
      }
    },
    [navigation, setTable],
  );

  const renderItem = useCallback<ListRenderItem<Table>>(
    ({ item, index }) => (
      <TableTile
        item={item}
        onPress={openTable}
        style={index % 2 === 0 ? styles.tileLeft : styles.tileRight}
      />
    ),
    [openTable],
  );

  const logout = useCallback(async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await clearSession();
      setLogoutOpen(false);
      onLogout();
    } finally {
      setLoggingOut(false);
    }
  }, [onLogout, loggingOut]);

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <View style={styles.headerLeft}>
          <View style={styles.logo}><Text style={styles.logoText}>BD</Text></View>
          <Text style={styles.title}>Floor Plan</Text>
        </View>
        <Pressable style={styles.logoutBtn} onPress={() => setLogoutOpen(true)} hitSlop={8}>
          <Text style={styles.logout}>Logout</Text>
        </Pressable>
      </View>

      <View style={styles.filters}>
        {FILTERS.map((f, i) => {
          const active = filter === f.key;
          return (
            <Pressable
              key={f.key}
              onPress={() => setFilter(f.key)}
              style={[
                styles.chip,
                i < FILTERS.length - 1 && styles.chipGap,
                active && styles.chipActive,
              ]}
            >
              <Text style={[styles.chipText, active && styles.chipTextActive]}>{f.label}</Text>
            </Pressable>
          );
        })}
      </View>

      <FlatList
        data={filtered}
        keyExtractor={(t) => t.id}
        numColumns={2}
        columnWrapperStyle={styles.column}
        contentContainerStyle={styles.list}
        refreshControl={<AppRefreshControl refreshing={refreshing} onRefresh={() => load(true)} />}
        ListEmptyComponent={
          <Text style={styles.empty}>No tables yet — ask manager to set up tables in Admin.</Text>
        }
        renderItem={renderItem}
        initialNumToRender={8}
        maxToRenderPerBatch={6}
        windowSize={5}
        removeClippedSubviews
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
    height: space.tap,
    paddingHorizontal: space.margin,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  headerLeft: { flexDirection: "row", alignItems: "center", gap: space.sm },
  logo: {
    width: 32, height: 32, borderRadius: 16, backgroundColor: colors.primaryContainer,
    alignItems: "center", justifyContent: "center",
  },
  logoText: { color: colors.onPrimaryContainer, fontWeight: "800", fontSize: 11 },
  title: { color: colors.primary, fontSize: 20, fontWeight: "600" },
  logoutBtn: { height: space.tap, justifyContent: "center", paddingLeft: space.md },
  logout: { color: colors.onSurfaceVariant, fontWeight: "600" },
  filters: {
    flexDirection: "row",
    flexWrap: "wrap",
    paddingHorizontal: space.margin,
    marginTop: space.lg,
    marginBottom: space.lg,
    paddingTop: space.sm,
  },
  chip: {
    minHeight: space.tap, paddingHorizontal: space.lg, borderRadius: 999, borderWidth: 1,
    borderColor: colors.outlineVariant, alignItems: "center", justifyContent: "center",
    marginBottom: space.sm, paddingVertical: space.sm,
  },
  chipGap: { marginRight: space.md },
  chipActive: { borderColor: colors.primary, backgroundColor: "rgba(227,194,142,0.1)" },
  chipText: { color: colors.onSurfaceVariant, fontWeight: "700", fontSize: 15 },
  chipTextActive: { color: colors.primary },
  column: { marginBottom: space.list },
  list: { paddingHorizontal: space.margin, paddingBottom: 100, paddingTop: space.sm },
  tile: {
    flex: 1, minHeight: 120, borderRadius: space.radius, padding: space.lg,
    backgroundColor: colors.surfaceLow, borderWidth: 1, borderColor: "transparent",
    justifyContent: "space-between",
  },
  tileLeft: { marginRight: space.list / 2 },
  tileRight: { marginLeft: space.list / 2 },
  tileCheck: { borderColor: colors.errorContainer, backgroundColor: "#1a1a1a" },
  tileTop: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" },
  tileName: { color: colors.onSurface, fontSize: 28, fontWeight: "700", letterSpacing: -0.5, flexShrink: 1, paddingRight: space.sm },
  badge: { paddingHorizontal: 6, paddingVertical: 2, borderRadius: 4 },
  badgeText: { fontSize: 9, fontWeight: "700", letterSpacing: 0.4, textTransform: "uppercase" },
  tileMeta: { color: colors.onSurfaceVariant, fontSize: 12, fontWeight: "500", marginTop: space.md },
  metaBusy: { color: colors.primary },
  metaCheck: { color: colors.error },
  empty: { color: colors.onSurfaceVariant, textAlign: "center", marginTop: space.xxl, paddingHorizontal: space.xl, lineHeight: 24 },
  modalOverlay: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.55)" },
  modalDismiss: { flex: 1 },
  modalSheet: {
    backgroundColor: colors.surfaceHigh,
    borderTopLeftRadius: space.xl, borderTopRightRadius: space.xl,
    padding: space.margin, paddingTop: space.lg,
    borderTopWidth: 1, borderColor: colors.outlineVariant,
  },
  modalTitle: { color: colors.onSurface, fontSize: 18, fontWeight: "700" },
  modalSub: { color: colors.onSurfaceVariant, fontSize: 13, marginTop: space.xs, marginBottom: space.lg },
  modalActions: { flexDirection: "row" },
  cancelBtn: {
    flex: 1, height: space.tap, borderRadius: space.sm, borderWidth: 1, marginRight: space.md,
    borderColor: colors.outlineVariant, alignItems: "center", justifyContent: "center",
  },
  cancelText: { color: colors.onSurfaceVariant, fontWeight: "600" },
  confirmBtn: {
    flex: 1, height: space.tap, borderRadius: space.sm,
    backgroundColor: colors.errorContainer, alignItems: "center", justifyContent: "center",
  },
  confirmDisabled: { opacity: 0.6 },
  confirmText: { color: colors.onErrorContainer, fontWeight: "700" },
});

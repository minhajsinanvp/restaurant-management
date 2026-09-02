import { useCallback, useState } from "react";
import { View, Text, Pressable, StyleSheet, ScrollView } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors, space } from "../theme";
import { api } from "../lib/api";
import { useCartActions, useCartState } from "../lib/cart";
import { AppRefreshControl } from "../components/AppRefreshControl";
import { useFocusPoll } from "../lib/useFocusPoll";

type TableDetail = {
  id?: string;
  name?: string;
  seats?: number;
  status?: string;
};

export function TableDetailScreen({ navigation, route }: { navigation: any; route: any }) {
  const params = route.params ?? {};
  const [detail, setDetail] = useState<TableDetail>({
    id: params.tableId,
    name: params.tableName,
    seats: params.seats,
    status: params.status,
  });
  const [refreshing, setRefreshing] = useState(false);
  const { count, tableId, tableName: cartTableName } = useCartState();
  const { setTable } = useCartActions();
  const insets = useSafeAreaInsets();

  const load = useCallback(async (pull = false) => {
    const id = params.tableId;
    if (!id) return;
    if (pull) setRefreshing(true);
    try {
      const data = await api(`/tables/${id}/`) as TableDetail;
      setDetail({
        id: data.id ?? id,
        name: data.name ?? params.tableName,
        seats: data.seats ?? params.seats,
        status: data.status ?? params.status,
      });
    } catch {
      // keep last known detail
    } finally {
      if (pull) setRefreshing(false);
    }
  }, [params.tableId, params.tableName, params.seats, params.status]);

  useFocusPoll(() => load(false), 4000);

  const occupied = (detail.status || "") !== "FREE";
  const tableName = detail.name || params.tableName || "Table";
  const status = detail.status || params.status || "—";
  const seats = detail.seats ?? params.seats;

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <Pressable style={styles.iconBtn} onPress={() => navigation.goBack()}>
          <Text style={styles.back}>←</Text>
        </Pressable>
        <Text style={styles.title}>{tableName}</Text>
        <View style={[styles.badge, occupied ? styles.badgeOcc : styles.badgeFree]}>
          <Text style={[styles.badgeText, occupied ? styles.badgeTextOcc : styles.badgeTextFree]}>
            {status === "BILLING" ? "Bill" : occupied ? "Busy" : "Free"}
          </Text>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={styles.scroll}
        refreshControl={<AppRefreshControl refreshing={refreshing} onRefresh={() => load(true)} />}
      >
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
            <Text style={styles.statLabel}>ORDER</Text>
            <Text style={styles.statValue}>{count}</Text>
          </View>
        </View>

        <Text style={styles.hint}>Open rounds and history show here after kitchen tickets sync.</Text>
      </ScrollView>

      <View style={[styles.footer, { paddingBottom: Math.max(insets.bottom, 20) }]}>
        <Pressable
          style={styles.cta}
          onPress={() => {
            if (tableId) setTable(tableId, cartTableName || tableName, false);
            navigation.navigate("OrderMenu");
          }}
        >
          <Text style={styles.ctaText}>+ TAKE NEW ORDER</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  header: {
    height: space.tap, paddingHorizontal: space.margin,
    flexDirection: "row", alignItems: "center", justifyContent: "space-between",
  },
  iconBtn: { width: space.tap, height: space.tap, alignItems: "center", justifyContent: "center" },
  back: { color: colors.primary, fontSize: 22 },
  title: { color: colors.onSurface, fontSize: 20, fontWeight: "700", flex: 1, textAlign: "center" },
  badge: { paddingHorizontal: 6, paddingVertical: 2, borderRadius: 4 },
  badgeOcc: { backgroundColor: colors.errorContainer },
  badgeFree: { backgroundColor: colors.tertiaryContainer },
  badgeText: { fontWeight: "700", fontSize: 9, letterSpacing: 0.4, textTransform: "uppercase" },
  badgeTextOcc: { color: colors.onErrorContainer },
  badgeTextFree: { color: colors.onTertiaryContainer },
  scroll: { flexGrow: 1, paddingBottom: space.xl },
  stats: {
    marginHorizontal: space.margin, marginTop: space.lg,
    backgroundColor: colors.surfaceLow, borderRadius: space.radius,
    borderWidth: 1, borderColor: colors.outlineVariant,
    flexDirection: "row", paddingVertical: space.lg,
  },
  stat: { flex: 1, alignItems: "center", gap: space.xs },
  statLabel: { color: colors.onSurfaceVariant, fontSize: 11, fontWeight: "700", letterSpacing: 0.8 },
  statValue: { color: colors.onSurface, fontSize: 28, fontWeight: "700" },
  statValueSmall: { color: colors.onSurface, fontSize: 16, fontWeight: "700" },
  hint: {
    marginTop: space.xxl, marginHorizontal: space.margin,
    color: colors.onSurfaceVariant, textAlign: "center", lineHeight: 22,
  },
  footer: {
    paddingHorizontal: space.margin,
    paddingTop: space.xl,
  },
  cta: {
    height: space.tap, backgroundColor: colors.primaryContainer, borderRadius: space.sm,
    alignItems: "center", justifyContent: "center",
  },
  ctaText: { color: colors.onPrimaryContainer, fontWeight: "800", fontSize: 14, letterSpacing: 0.6 },
});

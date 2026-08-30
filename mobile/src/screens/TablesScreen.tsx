import { useCallback, useState } from "react";
import { View, Text, Pressable, StyleSheet, FlatList, RefreshControl } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { colors } from "../theme";
import { api, clearSession, unwrapList } from "../lib/api";
import { useCart } from "../lib/cart";

type Table = { id: string; name: string; seats: number; zone: string | null; status: string };

export function TablesScreen({ navigation, onLogout }: { navigation: any; onLogout: () => void }) {
  const [tables, setTables] = useState<Table[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const cart = useCart();

  const load = useCallback(async () => {
    setRefreshing(true);
    try {
      const data = await api("/tables/");
      setTables(unwrapList<Table>(data));
    } finally {
      setRefreshing(false);
    }
  }, []);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  return (
    <View style={styles.root}>
      <View style={styles.top}>
        <View>
          <Text style={styles.title}>Floor</Text>
          <Text style={styles.sub}>Pick a table to start an order</Text>
        </View>
        <Pressable onPress={async () => { await clearSession(); onLogout(); }}>
          <Text style={styles.logout}>Logout</Text>
        </Pressable>
      </View>
      <FlatList
        data={tables}
        keyExtractor={(t) => t.id}
        numColumns={2}
        columnWrapperStyle={{ gap: 12 }}
        contentContainerStyle={{ gap: 12, paddingBottom: 40 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={load} tintColor={colors.gold} />}
        renderItem={({ item }) => (
          <Pressable
            style={[styles.tile, item.status === "FREE" ? styles.free : item.status === "BILLING" ? styles.bill : styles.busy]}
            onPress={() => { cart.setTable(item.id, item.name); navigation.navigate("Menu"); }}
          >
            <Text style={styles.tileName}>{item.name}</Text>
            <Text style={styles.tileMeta}>{item.seats} seats · {item.status}</Text>
          </Pressable>
        )}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg, padding: 16, paddingTop: 56 },
  top: { flexDirection: "row", justifyContent: "space-between", marginBottom: 16 },
  title: { color: colors.cream, fontSize: 28, fontWeight: "700" },
  sub: { color: colors.mute, marginTop: 4 },
  logout: { color: colors.gold, fontWeight: "600" },
  tile: { flex: 1, minHeight: 110, borderRadius: 16, padding: 14, borderWidth: 1, borderColor: colors.line, marginBottom: 4 },
  free: { backgroundColor: colors.free },
  busy: { backgroundColor: colors.busy },
  bill: { backgroundColor: "#2A2418" },
  tileName: { color: colors.cream, fontSize: 22, fontWeight: "700" },
  tileMeta: { color: colors.mute, marginTop: 8 },
});

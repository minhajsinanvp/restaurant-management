import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  View, Text, Pressable, StyleSheet, FlatList, TextInput, ActivityIndicator, ListRenderItem,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { MaterialDesignIcons } from "@react-native-vector-icons/material-design-icons";
import { colors, space } from "../theme";
import { useLayoutScale } from "../lib/layout";
import { useHoldRepeat } from "../lib/useHoldRepeat";
import { api, unwrapList } from "../lib/api";
import { useCartActions, useCartState } from "../lib/cart";
import {
  hasVariablePortions,
  lineDisplayName,
  portionOptions,
  type Portion,
} from "../lib/portions";
import { AppRefreshControl } from "../components/AppRefreshControl";
import { EmptyPlaceholder } from "../components/EmptyPlaceholder";
import { KeyboardSafeSheet } from "../components/KeyboardSafeSheet";

type MenuItem = {
  id: string; name: string; price: number; available: boolean; is_veg: boolean;
  is_favourite?: boolean;
  price_half?: number | null;
  price_three_quarter?: number | null;
  price_quarter?: number | null;
  category_id: string; category_name: string; description?: string;
};

type Table = { id: string; name: string; seats: number; status: string };

type RowProps = {
  item: MenuItem;
  qty: number;
  note: string;
  onAdd: (item: MenuItem) => void;
  onDec: (id: string) => void;
  onInc: (item: MenuItem) => void;
  onEditNote: (item: MenuItem, note: string) => void;
  tap: number;
};

function HoldPressable({
  style,
  onStep,
  children,
}: {
  style: object;
  onStep: () => void;
  children: React.ReactNode;
}) {
  const hold = useHoldRepeat(onStep);
  return (
    <Pressable
      style={style}
      onPressIn={hold.onPressIn}
      onPressOut={hold.onPressOut}
      hitSlop={8}
      android_ripple={{ color: "rgba(227,194,142,0.25)" }}
    >
      {children}
    </Pressable>
  );
}

const MenuRow = memo(function MenuRow({
  item,
  qty,
  note,
  onAdd,
  onDec,
  onInc,
  onEditNote,
  tap,
}: RowProps) {
  return (
    <View style={[styles.row, qty > 0 && styles.rowActive, { minHeight: tap + 8 }]}>
      <View style={styles.rowBody}>
        <View style={styles.nameRow}>
          <View style={[styles.diet, item.is_veg ? styles.veg : styles.nonVeg]}>
            <View style={[styles.dietDot, item.is_veg ? styles.vegDot : styles.nonVegDot]} />
          </View>
          <Text style={styles.name} numberOfLines={2}>{item.name}</Text>
          {item.is_favourite ? (
            <MaterialDesignIcons name="star" size={16} color={colors.star} style={styles.favStar} />
          ) : null}
        </View>
        {item.description ? <Text style={styles.desc} numberOfLines={1}>{item.description}</Text> : null}
        <Text style={styles.price}>₹{item.price}</Text>
        {qty > 0 ? (
          <Pressable
            onPress={() => onEditNote(item, note)}
            hitSlop={space.hitSlop}
            style={styles.remarkHit}
          >
            {note ? (
              <Text style={styles.rowNote} numberOfLines={2}>** {note}</Text>
            ) : (
              <Text style={styles.rowNoteHint}>Add remark</Text>
            )}
          </Pressable>
        ) : null}
      </View>
      {qty === 0 ? (
        <HoldPressable style={[styles.addBtn, { minHeight: tap }]} onStep={() => onAdd(item)}>
          <Text style={styles.addText}>+ ADD</Text>
        </HoldPressable>
      ) : (
        <View style={[styles.qtyBox, { minHeight: tap }]}>
          <HoldPressable style={styles.qtyHit} onStep={() => onDec(item.id)}>
            <Text style={styles.qtySym}>−</Text>
          </HoldPressable>
          <Text style={styles.qty}>{qty}</Text>
          <HoldPressable style={styles.qtyHit} onStep={() => onInc(item)}>
            <Text style={styles.qtySym}>+</Text>
          </HoldPressable>
        </View>
      )}
    </View>
  );
});

const FAV_TAB = "Favourites";

type RemarkTarget = { id: string; name: string; note: string };

export function MenuScreen({ navigation }: { navigation: any }) {
  const [items, setItems] = useState<MenuItem[]>([]);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [category, setCategory] = useState("All");
  const [tablePickerOpen, setTablePickerOpen] = useState(false);
  const [freeTables, setFreeTables] = useState<Table[]>([]);
  const [loadingTables, setLoadingTables] = useState(false);
  const [pendingItem, setPendingItem] = useState<MenuItem | null>(null);
  const [pendingPortion, setPendingPortion] = useState<{
    portion: Portion;
    price: number;
  } | null>(null);
  const [portionPickItem, setPortionPickItem] = useState<MenuItem | null>(null);
  const [remarkTarget, setRemarkTarget] = useState<RemarkTarget | null>(null);
  const [remarkDraft, setRemarkDraft] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const { tableId, tableName, count, total, qtyById, noteById } = useCartState();
  const { add, setQty, beginOrder, setLineNote } = useCartActions();
  const insets = useSafeAreaInsets();
  const layout = useLayoutScale();
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const searchRef = useRef<TextInput>(null);


  const openRemark = useCallback((item: { id: string; name: string }, note = "") => {
    setRemarkTarget({ id: item.id, name: item.name, note });
    setRemarkDraft(note);
  }, []);

  const closeRemark = useCallback(() => {
    setRemarkTarget(null);
    setRemarkDraft("");
  }, []);

  const saveRemark = useCallback(() => {
    if (!remarkTarget) return;
    setLineNote(remarkTarget.id, remarkDraft.trim());
    closeRemark();
  }, [remarkTarget, remarkDraft, setLineNote, closeRemark]);

  const loadMenu = useCallback(async (pull = false) => {
    if (pull) setRefreshing(true);
    try {
      const data = await api("/menu-items/");
      setItems(unwrapList<MenuItem>(data as any));
    } catch {
      setItems([]);
    } finally {
      if (pull) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadMenu(false);
  }, [loadMenu]);

  useEffect(() => {
    if (searchTimer.current) clearTimeout(searchTimer.current);
    searchTimer.current = setTimeout(() => setDebouncedSearch(search.trim().toLowerCase()), 150);
    return () => {
      if (searchTimer.current) clearTimeout(searchTimer.current);
    };
  }, [search]);

  const loadFreeTables = useCallback(async () => {
    setLoadingTables(true);
    try {
      const data = await api("/tables/");
      const all = unwrapList<Table>(data as any);
      setFreeTables(all.filter((t) => t.status === "FREE"));
    } catch {
      setFreeTables([]);
    } finally {
      setLoadingTables(false);
    }
  }, []);

  const openTablePicker = useCallback(
    (item: MenuItem | null) => {
      setPendingItem(item);
      setTablePickerOpen(true);
      loadFreeTables();
    },
    [loadFreeTables],
  );

  const closeTablePicker = useCallback(() => {
    setTablePickerOpen(false);
    setPendingItem(null);
    setPendingPortion(null);
  }, []);

  const pickTable = useCallback(
    (table: Table) => {
      const first = pendingItem;
      if (first) {
        const portion = pendingPortion?.portion ?? "FULL";
        const unitPrice = pendingPortion?.price ?? first.price;
        beginOrder(table.id, table.name, {
          menuItemId: first.id,
          name: lineDisplayName(first.name, portion),
          unitPrice,
          portion,
        });
      } else {
        beginOrder(table.id, table.name);
      }
      setTablePickerOpen(false);
      setPendingItem(null);
      setPendingPortion(null);
    },
    [pendingItem, pendingPortion, beginOrder],
  );

  const hasFavourites = useMemo(
    () => items.some((i) => i.available && i.is_favourite),
    [items],
  );

  const categories = useMemo(() => {
    const names: string[] = [];
    const seen = new Set<string>();
    for (const i of items) {
      if (!i.available) continue;
      const n = i.category_name || "Other";
      if (!seen.has(n)) {
        seen.add(n);
        names.push(n);
      }
    }
    return hasFavourites ? ["All", FAV_TAB, ...names] : ["All", ...names];
  }, [items, hasFavourites]);

  useEffect(() => {
    if (category === FAV_TAB && !hasFavourites) setCategory("All");
  }, [category, hasFavourites]);

  const visible = useMemo(() => {
    const out: MenuItem[] = [];
    for (const i of items) {
      if (!i.available) continue;
      if (category === FAV_TAB) {
        if (!i.is_favourite) continue;
      } else if (category !== "All" && (i.category_name || "Other") !== category) {
        continue;
      }
      if (debouncedSearch && !i.name.toLowerCase().includes(debouncedSearch)) continue;
      out.push(i);
    }
    return out;
  }, [items, category, debouncedSearch]);

  const commitAdd = useCallback(
    (item: MenuItem, portion: Portion, price: number) => {
      const payload = {
        menuItemId: item.id,
        name: lineDisplayName(item.name, portion),
        unitPrice: price,
        portion,
      };
      if (!tableId) {
        setPendingItem(item);
        setPendingPortion({ portion, price });
        setTablePickerOpen(true);
        loadFreeTables();
        return;
      }
      add(payload);
    },
    [tableId, add, loadFreeTables],
  );

  const onAdd = useCallback(
    (item: MenuItem) => {
      if (hasVariablePortions(item)) {
        setPortionPickItem(item);
        return;
      }
      commitAdd(item, "FULL", item.price);
    },
    [commitAdd],
  );

  const onDec = useCallback((id: string) => {
    setQty(id, (n) => n - 1);
  }, [setQty]);

  const onInc = useCallback((item: MenuItem) => {
    if (hasVariablePortions(item)) {
      setPortionPickItem(item);
      return;
    }
    commitAdd(item, "FULL", item.price);
  }, [commitAdd]);

  const onEditNote = useCallback(
    (item: MenuItem, note: string) => {
      openRemark(item, note);
    },
    [openRemark],
  );

  const renderItem = useCallback<ListRenderItem<MenuItem>>(
    ({ item }) => (
      <MenuRow
        item={item}
        qty={qtyById[item.id] ?? 0}
        note={noteById[item.id] ?? ""}
        onAdd={onAdd}
        onDec={onDec}
        onInc={onInc}
        onEditNote={onEditNote}
        tap={layout.tap}
      />
    ),
    [qtyById, noteById, onAdd, onDec, onInc, onEditNote, layout.tap],
  );

  const listPad = useMemo(
    () => [styles.listContent, { paddingBottom: count > 0 ? 140 : space.xl }],
    [count],
  );

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={[styles.header, { height: layout.tapLg, paddingHorizontal: layout.margin }]}>
        <Pressable
          style={[styles.iconBtn, { width: layout.tap, height: layout.tap }]}
          onPress={() => {
            if (navigation.canGoBack()) navigation.goBack();
            else navigation.navigate("Tables");
          }}
        >
          <MaterialDesignIcons name="arrow-left" size={layout.tabIcon} color={colors.primary} />
        </Pressable>
        {tableId ? (
          <View style={styles.titleBtn}>
            <Text style={[styles.title, { fontSize: layout.title }]} numberOfLines={1}>
              Order · {tableName}
            </Text>
          </View>
        ) : (
          <Pressable style={styles.titleBtn} onPress={() => openTablePicker(null)}>
            <Text style={[styles.title, { fontSize: layout.title }]} numberOfLines={1}>
              Pick a table
            </Text>
            <MaterialDesignIcons name="chevron-down" size={18} color={colors.primary} />
          </Pressable>
        )}
        <Pressable
          style={[styles.iconBtn, { width: layout.tap, height: layout.tap }]}
          onPress={() => { if (count > 0) navigation.navigate("Review"); }}
        >
          <MaterialDesignIcons name="clipboard-list-outline" size={layout.tabIcon} color={colors.primary} />
          {count > 0 ? (
            <View style={styles.badge}><Text style={styles.badgeText}>{count}</Text></View>
          ) : null}
        </Pressable>
      </View>

      {!tableId ? (
        <Pressable style={styles.banner} onPress={() => openTablePicker(null)}>
          <MaterialDesignIcons name="table-furniture" size={20} color={colors.primary} />
          <Text style={styles.bannerText}>Choose an available table to start ordering</Text>
        </Pressable>
      ) : null}

      <View style={[styles.searchWrap, { marginHorizontal: layout.margin }]}>
        <MaterialDesignIcons name="magnify" size={22} color={colors.onSurfaceVariant} style={styles.searchIcon} />
        <TextInput
          ref={searchRef}
          style={[styles.search, { fontSize: layout.body, minHeight: layout.tap }]}
          placeholder="Search menu… (tap or hold + to add qty)"
          placeholderTextColor={colors.onSurfaceVariant}
          value={search}
          onChangeText={setSearch}
          autoCorrect={false}
          autoCapitalize="none"
          clearButtonMode="while-editing"
        />
      </View>

      <View style={styles.chipsRow}>
        <FlatList
          horizontal
          data={categories}
          keyExtractor={(c) => c}
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.chips}
          initialNumToRender={8}
          renderItem={({ item: c }) => {
            const active = category === c;
            const isFav = c === FAV_TAB;
            return (
              <Pressable onPress={() => setCategory(c)} style={[styles.chip, active && styles.chipActive]}>
                {isFav ? (
                  <MaterialDesignIcons
                    name="star"
                    size={15}
                    color={active ? colors.onPrimaryContainer : colors.star}
                    style={{ marginRight: 4 }}
                  />
                ) : null}
                <Text style={[styles.chipText, active && styles.chipTextActive]}>{c}</Text>
              </Pressable>
            );
          }}
        />
      </View>

      <FlatList
        data={visible}
        keyExtractor={(i) => i.id}
        renderItem={renderItem}
        contentContainerStyle={listPad}
        initialNumToRender={10}
        maxToRenderPerBatch={8}
        updateCellsBatchingPeriod={50}
        windowSize={7}
        removeClippedSubviews
        keyboardShouldPersistTaps="handled"
        ListEmptyComponent={
          <EmptyPlaceholder
            icon={category === FAV_TAB ? "star-outline" : "food-outline"}
            title={category === FAV_TAB ? "No favourites yet" : "No items here"}
            subtitle={
              category === FAV_TAB
                ? "Mark specials with a star in Admin → Menu."
                : "Try another category or clear search."
            }
          />
        }
        refreshControl={
          <AppRefreshControl refreshing={refreshing} onRefresh={() => loadMenu(true)} />
        }
      />

      {count > 0 ? (
        <View style={[styles.sticky, { paddingBottom: Math.max(insets.bottom, 8) }]}>
          <View>
            <Text style={styles.stickyMeta}>{count} items{tableName ? ` · ${tableName}` : ""}</Text>
            <Text style={styles.stickyTotal}>₹{total}</Text>
          </View>
          <Pressable style={styles.reviewBtn} onPress={() => navigation.navigate("Review")}>
            <Text style={styles.reviewText}>Review Order</Text>
            <MaterialDesignIcons name="arrow-right" size={18} color={colors.onPrimaryContainer} />
          </Pressable>
        </View>
      ) : null}

      <KeyboardSafeSheet visible={!!portionPickItem} onClose={() => setPortionPickItem(null)}>
        <Text style={styles.modalTitle}>Plate size</Text>
        <Text style={styles.modalSub}>
          {portionPickItem ? `Choose size for “${portionPickItem.name}”` : ""}
        </Text>
        {portionPickItem
          ? portionOptions(portionPickItem).map((opt) => (
              <Pressable
                key={opt.portion}
                style={styles.tableRow}
                onPress={() => {
                  const item = portionPickItem;
                  setPortionPickItem(null);
                  commitAdd(item, opt.portion, opt.price);
                }}
              >
                <View>
                  <Text style={styles.tableName}>{opt.label}</Text>
                  <Text style={styles.tableMeta}>₹{opt.price}</Text>
                </View>
                <MaterialDesignIcons name="chevron-right" size={22} color={colors.primary} />
              </Pressable>
            ))
          : null}
        <Pressable style={styles.cancelBtn} onPress={() => setPortionPickItem(null)}>
          <Text style={styles.cancelText}>Cancel</Text>
        </Pressable>
      </KeyboardSafeSheet>

      <KeyboardSafeSheet visible={tablePickerOpen} onClose={closeTablePicker}>
        <Text style={styles.modalTitle}>Available tables</Text>
        <Text style={styles.modalSub}>
          {pendingItem
            ? `Then add “${pendingItem.name}” to the order`
            : "Only free tables are shown"}
        </Text>
        {loadingTables ? (
          <ActivityIndicator color={colors.primary} style={{ marginVertical: 24 }} />
        ) : freeTables.length === 0 ? (
          <Text style={styles.emptyTables}>No free tables right now.</Text>
        ) : (
          <FlatList
            data={freeTables}
            keyExtractor={(t) => t.id}
            style={styles.tableList}
            keyboardShouldPersistTaps="handled"
            renderItem={({ item: t }) => (
              <Pressable style={styles.tableRow} onPress={() => pickTable(t)}>
                <View>
                  <Text style={styles.tableName}>{t.name}</Text>
                  <Text style={styles.tableMeta}>{t.seats} seats · Free</Text>
                </View>
                <MaterialDesignIcons name="chevron-right" size={22} color={colors.primary} />
              </Pressable>
            )}
          />
        )}
        <Pressable style={styles.cancelBtn} onPress={closeTablePicker}>
          <Text style={styles.cancelText}>Cancel</Text>
        </Pressable>
      </KeyboardSafeSheet>

      <KeyboardSafeSheet visible={!!remarkTarget} onClose={closeRemark}>
        <Text style={styles.modalTitle}>Item remark</Text>
        <Text style={styles.modalSub}>
          {remarkTarget ? `Kitchen note for “${remarkTarget.name}”` : ""}
        </Text>
        <TextInput
          style={styles.remarkInput}
          placeholder="e.g. Extra spicy, no onion…"
          placeholderTextColor={colors.onSurfaceVariant}
          value={remarkDraft}
          onChangeText={setRemarkDraft}
          multiline
          autoFocus
          maxLength={200}
        />
        <View style={styles.remarkActions}>
          <Pressable style={styles.remarkCancelBtn} onPress={closeRemark}>
            <Text style={styles.cancelText}>{remarkTarget?.note ? "Cancel" : "Skip"}</Text>
          </Pressable>
          <Pressable style={styles.saveRemarkBtn} onPress={saveRemark}>
            <Text style={styles.saveRemarkText}>Save remark</Text>
          </Pressable>
        </View>
      </KeyboardSafeSheet>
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
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceHigh,
  },
  iconBtn: { width: space.tap, height: space.tap, alignItems: "center", justifyContent: "center" },
  titleBtn: { flex: 1, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: space.xs },
  title: { textAlign: "center", color: colors.onSurface, fontSize: 18, fontWeight: "600", maxWidth: "85%" },
  banner: {
    marginHorizontal: space.margin, marginTop: space.md,
    paddingHorizontal: space.md, paddingVertical: space.md, borderRadius: space.sm,
    backgroundColor: "rgba(196,165,116,0.12)", borderWidth: 1, borderColor: colors.primary,
    flexDirection: "row", alignItems: "center", gap: space.sm,
  },
  bannerText: { color: colors.primary, fontSize: 13, fontWeight: "600", flex: 1 },
  badge: {
    position: "absolute", top: space.sm, right: space.sm,
    backgroundColor: colors.error, minWidth: 16, height: 16, borderRadius: 8, paddingHorizontal: 3,
    alignItems: "center", justifyContent: "center",
  },
  badgeText: { color: "#1a0000", fontSize: 10, fontWeight: "800" },
  searchWrap: {
    marginHorizontal: space.margin, marginTop: space.lg, marginBottom: space.md,
    height: space.tap, borderRadius: space.radius, backgroundColor: colors.surfaceLow,
    borderWidth: 1, borderColor: colors.outlineVariant, flexDirection: "row", alignItems: "center",
  },
  searchIcon: { marginLeft: space.md },
  search: { flex: 1, color: colors.onSurface, fontSize: 16, paddingHorizontal: space.sm, paddingVertical: 0 },
  chipsRow: { height: 56, marginBottom: space.sm },
  chips: { paddingHorizontal: space.margin, gap: space.sm, alignItems: "center" },
  chip: {
    minHeight: space.tap, paddingHorizontal: space.lg, borderRadius: 999, backgroundColor: colors.surfaceLow,
    borderWidth: 1, borderColor: colors.outlineVariant, justifyContent: "center",
    flexDirection: "row", alignItems: "center", paddingVertical: space.sm,
  },
  chipActive: { backgroundColor: colors.primaryContainer, borderColor: colors.primaryContainer },
  chipText: { color: colors.onSurface, fontWeight: "700", fontSize: 15 },
  chipTextActive: { color: colors.onPrimaryContainer },
  favStar: { marginLeft: 2 },
  listContent: {
    paddingHorizontal: space.margin,
    paddingTop: space.sm,
    gap: space.list,
    flexGrow: 1,
  },
  row: {
    backgroundColor: colors.surfaceLow, borderRadius: space.radius, paddingVertical: space.md,
    paddingHorizontal: space.lg, minHeight: 88,
    flexDirection: "row", alignItems: "center", gap: space.md,
    borderWidth: 1, borderColor: "transparent",
  },
  rowActive: { borderColor: "rgba(227,194,142,0.3)", backgroundColor: colors.surfaceContainer },
  rowBody: { flex: 1, gap: space.xs },
  nameRow: { flexDirection: "row", alignItems: "center", gap: space.sm },
  diet: { width: 14, height: 14, borderRadius: 2, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  veg: { borderColor: "#16a34a" },
  nonVeg: { borderColor: "#dc2626" },
  dietDot: { width: 8, height: 8, borderRadius: 4 },
  vegDot: { backgroundColor: "#16a34a" },
  nonVegDot: { backgroundColor: "#dc2626" },
  name: { color: colors.onSurface, fontSize: 17, fontWeight: "500", flexShrink: 1 },
  desc: { color: colors.onSurfaceVariant, fontSize: 12 },
  price: { color: colors.primary, fontSize: 18, fontWeight: "700", marginTop: space.xs },
  remarkHit: { paddingVertical: space.sm, marginTop: 2 },
  rowNote: { color: colors.primary, fontSize: 13, fontWeight: "600" },
  rowNoteHint: { color: colors.onSurfaceVariant, fontSize: 13, fontWeight: "600" },
  addBtn: {
    minWidth: 100, minHeight: space.tapLg, paddingHorizontal: 20, borderRadius: space.sm,
    borderWidth: 2, borderColor: colors.primary, alignItems: "center", justifyContent: "center",
    backgroundColor: "rgba(227,194,142,0.08)",
  },
  addText: { color: colors.primary, fontWeight: "800", fontSize: 15, letterSpacing: 0.5 },
  qtyBox: {
    minHeight: space.tapLg, borderRadius: space.sm, borderWidth: 2, borderColor: colors.primary,
    backgroundColor: colors.surfaceLow, flexDirection: "row", alignItems: "center",
  },
  qtyHit: {
    minWidth: 52, minHeight: space.tapLg, paddingHorizontal: 4,
    alignItems: "center", justifyContent: "center",
  },
  qtySym: { color: colors.primary, fontSize: 26, fontWeight: "700", lineHeight: 28 },
  qty: {
    minWidth: 36, textAlign: "center", color: colors.onSurface,
    fontWeight: "800", fontSize: 18,
  },
  sticky: {
    position: "absolute", left: 0, right: 0, bottom: 0,
    backgroundColor: colors.surfaceHighest, borderTopWidth: 1, borderTopColor: colors.outlineVariant,
    paddingHorizontal: space.margin, paddingTop: space.md,
    flexDirection: "row", alignItems: "center", justifyContent: "space-between", minHeight: 88,
    gap: space.md,
  },
  stickyMeta: { color: colors.onSurfaceVariant, fontSize: 12 },
  stickyTotal: { color: colors.onSurface, fontSize: 20, fontWeight: "600", marginTop: 2 },
  reviewBtn: {
    backgroundColor: colors.primaryContainer, minHeight: space.tapLg, paddingHorizontal: 24,
    borderRadius: space.radius, flexDirection: "row", alignItems: "center", gap: space.sm,
  },
  reviewText: { color: colors.onPrimaryContainer, fontWeight: "800", fontSize: 15 },
  modalOverlay: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.55)" },
  modalDismiss: { flex: 1 },
  modalSheet: {
    maxHeight: "70%", backgroundColor: colors.surfaceHigh,
    borderTopLeftRadius: space.xl, borderTopRightRadius: space.xl,
    padding: space.margin, paddingTop: space.lg, borderTopWidth: 1, borderColor: colors.outlineVariant,
    gap: space.sm,
  },
  modalTitle: { color: colors.onSurface, fontSize: 18, fontWeight: "700" },
  modalSub: { color: colors.onSurfaceVariant, fontSize: 13, marginBottom: space.sm },
  emptyTables: { color: colors.onSurfaceVariant, textAlign: "center", paddingVertical: space.xl },
  tableList: { maxHeight: 320 },
  tableRow: {
    flexDirection: "row", alignItems: "center", justifyContent: "space-between",
    minHeight: space.tapLg, paddingVertical: space.md,
    borderBottomWidth: 1, borderBottomColor: colors.outlineVariant,
  },
  tableName: { color: colors.onSurface, fontSize: 18, fontWeight: "700" },
  tableMeta: { color: colors.onSurfaceVariant, fontSize: 12, marginTop: space.xs },
  cancelBtn: {
    marginTop: space.md, minHeight: space.tapLg, borderRadius: space.sm, borderWidth: 1,
    borderColor: colors.outlineVariant, alignItems: "center", justifyContent: "center",
  },
  cancelText: { color: colors.onSurfaceVariant, fontWeight: "600" },
  remarkInput: {
    minHeight: 96, borderRadius: space.sm, borderWidth: 1, borderColor: colors.outlineVariant,
    backgroundColor: colors.surfaceLow, color: colors.onSurface, fontSize: 15,
    padding: space.md, textAlignVertical: "top", marginTop: space.sm,
  },
  remarkActions: { flexDirection: "row", gap: space.md, marginTop: space.md },
  remarkCancelBtn: {
    minHeight: space.tapLg, borderRadius: space.sm, borderWidth: 1, flex: 1,
    borderColor: colors.outlineVariant, alignItems: "center", justifyContent: "center",
  },
  saveRemarkBtn: {
    minHeight: space.tapLg, borderRadius: space.sm, flex: 1,
    backgroundColor: colors.primaryContainer, alignItems: "center", justifyContent: "center",
  },
  saveRemarkText: { color: colors.onPrimaryContainer, fontWeight: "700" },
});

"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { AdminTabs } from "@/components/admin/AdminTabs";
import { AdminThumb } from "@/components/admin/AdminThumb";
import { ItemModifierGroupsField } from "@/components/admin/ItemModifierGroupsField";
import { KitchenNotesPanel } from "@/components/admin/KitchenNotesPanel";
import { ModifierGroupsPanel } from "@/components/admin/ModifierGroupsPanel";
import { api, apiUpload, ApiError } from "@/lib/admin/api";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import { setItemsAvailability, type AvailabilityScope } from "@/lib/admin/itemAvailability";
import { setItemPromoted } from "@/lib/admin/itemPromotion";
import { activeKitchenNoteCount, useKitchenNotes } from "@/lib/admin/kitchenNotes";
import {
  ITEM_SIZES_MAX,
  NEW_SIZE_CHOICE,
  newSizeRow,
  removedSizeNames,
  sizeNameChoices,
  sizeRowsFrom,
  sizeRowsProblem,
  starterSizeRows,
  withListSpelling,
  type PriceMode,
  type SizeRow,
} from "@/lib/admin/itemSizes";
import { menuItemSaveBody } from "@/lib/admin/menuItemBody";
import { sameIds, setItemModifierGroups, useModifierGroups } from "@/lib/admin/modifierGroups";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import type { Category, MenuItem, MenuItemVariant, TaxProfile } from "@/lib/admin/types";
import { VARIANT_SHORT_NAME_MAX, variantSaveBody, variantShortNameFallback } from "@/lib/admin/variantBody";
import {
  applyAvailability,
  availabilityCounts,
  isUnavailable,
  matchesAvailability,
  type AvailabilityFilter,
} from "@/lib/menuAvailability";
import {
  applyPromotion,
  isPromotionOn,
  pendingPromotion,
  promoteNote,
  promotionSinceLine,
} from "@/lib/menuPromotion";
import { currencySymbol, formatCurrency } from "@/lib/money";
import {
  hasPacking,
  itemPackingCharge,
  packingChargeError,
  packingChargeInput,
} from "@/lib/pos/packing";
import { fieldErrorsFrom } from "@/lib/shopProfile";
import { isManagerRole } from "@/lib/roles";
import { tenantCurrency } from "@/lib/tenantLocale";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

const DEFAULT_VARIANT_NAMES = ["Half", "Full", "Quarter", "Regular", "Small", "Large"];
const VARIANT_NAMES_KEY = "meelmate.admin.variant_names";

type MenuTab = "items" | "categories" | "variants" | "modifiers" | "notes";

/** The Show chips: availability, or promoted now (promote-item.md § Admin → Menu). */
type ItemStatusFilter = AvailabilityFilter | "promoted";

const AVAILABILITY_FILTERS: { id: ItemStatusFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "available", label: "Available" },
  { id: "unavailable", label: "Not available" },
  { id: "promoted", label: "Promoted" },
];

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function loadStoredVariantNames(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(VARIANT_NAMES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    return Array.isArray(parsed)
      ? parsed.filter((n): n is string => typeof n === "string" && n.trim().length > 0)
      : [];
  } catch {
    return [];
  }
}

function saveStoredVariantNames(names: string[]) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(VARIANT_NAMES_KEY, JSON.stringify(names));
}

function mergeVariantNames(...groups: string[][]) {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const group of groups) {
    for (const raw of group) {
      const name = raw.trim();
      if (!name) continue;
      const key = name.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(name);
    }
  }
  return out;
}

export default function MenuPage() {
  const router = useRouter();
  const session = useAdminSession();
  const { confirm, dialog } = useConfirmDialog();
  // Tax (GST) off: no tax picker, the item's tax is left as it is (no GST on new bills).
  // Stock off: no recipe share (it only feeds stock and profit per item).
  const shop = useTenantFeatures(session.ready && !!session.token);
  const taxOn = shop.has("settings.tax");
  const stockOn = shop.has("inventory.stock");
  const [categories, setCategories] = useState<Category[]>([]);
  const [items, setItems] = useState<MenuItem[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [taxProfiles, setTaxProfiles] = useState<TaxProfile[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [catName, setCatName] = useState("");
  const [editingCatId, setEditingCatId] = useState<string | null>(null);
  const [catFormOpen, setCatFormOpen] = useState(false);
  const [catImageFile, setCatImageFile] = useState<File | null>(null);
  const [catImagePreview, setCatImagePreview] = useState<string | null>(null);
  const [catClearImage, setCatClearImage] = useState(false);

  const [itemName, setItemName] = useState("");
  const [itemPrice, setItemPrice] = useState("");
  // Price: One price | Sizes (catalog.md § Sizes on the item form); sizes save with the item.
  const [itemPriceMode, setItemPriceMode] = useState<PriceMode>("one");
  const [itemSizes, setItemSizes] = useState<SizeRow[]>([]);
  const [itemSizesError, setItemSizesError] = useState<string | null>(null);
  const [itemCategory, setItemCategory] = useState("");
  const [itemTaxProfile, setItemTaxProfile] = useState("");
  // Per-unit packing charge on parcel orders (packing-charge.md); "" = 0.
  const [itemPacking, setItemPacking] = useState("");
  // Quick bill short code (quick-bill.md § Short codes): letters / digits, upper case.
  const [itemShortCode, setItemShortCode] = useState("");
  const [itemShortCodeError, setItemShortCodeError] = useState<string | null>(null);
  const [itemPackingTouched, setItemPackingTouched] = useState(false);
  const [itemPackingServerError, setItemPackingServerError] = useState<string | null>(null);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [itemFormOpen, setItemFormOpen] = useState(false);
  const [itemImageFile, setItemImageFile] = useState<File | null>(null);
  const [itemImagePreview, setItemImagePreview] = useState<string | null>(null);
  const [itemClearImage, setItemClearImage] = useState(false);
  // Modifier groups on the item being edited, in POS order (modifiers.md § Admin UI).
  const [itemGroupIds, setItemGroupIds] = useState<string[]>([]);
  const [itemGroupIdsSaved, setItemGroupIdsSaved] = useState<string[]>([]);
  const modifiers = useModifierGroups(session.ready && Boolean(session.token));
  const activeModifierGroups = useMemo(
    () => (modifiers.groups ?? []).filter((g) => g.is_active),
    [modifiers.groups],
  );
  const canEditMenu = isManagerRole(session.user?.role);
  const editingItem = items.find((i) => i.id === editingItemId) ?? null;
  const itemPackingError = (itemPackingTouched ? packingChargeError(itemPacking) : null) || itemPackingServerError;
  // Preset kitchen notes (kitchen-notes.md § Admin UI).
  const kitchenNotes = useKitchenNotes(session.ready && Boolean(session.token));

  const [variantItemId, setVariantItemId] = useState("");
  const [variantName, setVariantName] = useState("");
  const [variantPrice, setVariantPrice] = useState("");
  // Part of the item's recipe one unit of this size uses (reporting.md § Item profit).
  const [variantShare, setVariantShare] = useState("1");
  // Printed on the bill after the item, "CHICKEN BIRIYANI (Q)"; "" = the first letter (variantBody.ts).
  const [variantShortName, setVariantShortName] = useState("");
  const [variantShortNameError, setVariantShortNameError] = useState<string | null>(null);
  const [editingVariantId, setEditingVariantId] = useState<string | null>(null);
  const [customVariantNames, setCustomVariantNames] = useState<string[]>([]);
  const [newVariantLabel, setNewVariantLabel] = useState("");
  const [menuTab, setMenuTab] = useState<MenuTab>("items");
  // Available / not available (item-availability.md § Admin UI). "all" or a category id.
  const [itemCatFilter, setItemCatFilter] = useState("all");
  const [itemStatusFilter, setItemStatusFilter] = useState<ItemStatusFilter>("all");
  const [selectedItemIds, setSelectedItemIds] = useState<Set<string>>(() => new Set());
  // Items with an availability save in flight (their switches wait; bulk buttons wait for all).
  const [pendingAvailIds, setPendingAvailIds] = useState<Set<string>>(() => new Set());
  const [availNote, setAvailNote] = useState<string | null>(null);
  // Items with a Promote save in flight (their switch waits).
  const [pendingPromoIds, setPendingPromoIds] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    setCustomVariantNames(loadStoredVariantNames());
  }, []);

  const filterCategory = categories.find((c) => c.id === itemCatFilter) ?? null;
  useEffect(() => {
    // The filtered category was removed → back to the whole menu.
    if (itemCatFilter !== "all" && categories.length > 0 && !filterCategory) setItemCatFilter("all");
  }, [categories.length, filterCategory, itemCatFilter]);
  const catItems = useMemo(
    () => (filterCategory ? items.filter((i) => i.category === filterCategory.id) : items),
    [filterCategory, items],
  );
  const visibleItems = useMemo(
    () =>
      catItems.filter((i) =>
        itemStatusFilter === "promoted" ? isPromotionOn(i.promotion) : matchesAvailability(i, itemStatusFilter),
      ),
    [catItems, itemStatusFilter],
  );
  const catCounts = useMemo(
    () => ({ ...availabilityCounts(catItems), promoted: catItems.filter((i) => isPromotionOn(i.promotion)).length }),
    [catItems],
  );
  const unavailableTotal = useMemo(() => availabilityCounts(items).unavailable, [items]);
  const selectedVisible = visibleItems.filter((i) => selectedItemIds.has(i.id));
  const allVisibleSelected = visibleItems.length > 0 && selectedVisible.length === visibleItems.length;
  const availSaving = pendingAvailIds.size > 0;

  const usedVariantNames = useMemo(
    () => items.flatMap((item) => item.variants.map((v) => v.name)),
    [items],
  );

  const variantNameOptions = useMemo(
    () => mergeVariantNames(DEFAULT_VARIANT_NAMES, customVariantNames, usedVariantNames),
    [customVariantNames, usedVariantNames],
  );

  const load = useCallback(async () => {
    try {
      const [cats, menu, taxes] = await Promise.all([
        api<Category[]>("/catalog/categories/", { remember: true }),
        api<MenuItem[]>("/catalog/items/", { remember: true }),
        api<TaxProfile[]>("/tax-profiles/", { remember: true }),
      ]);
      setCategories(cats);
      setItems(menu);
      setTaxProfiles(taxes);
      setItemCategory((prev) => prev || cats[0]?.id || "");
      setVariantItemId((prev) => prev || menu[0]?.id || "");
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
    setLoaded(true);
  }, [router]);

  useRememberedRefresh(load);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  function resetItemForm() {
    setEditingItemId(null);
    setItemName("");
    setItemPrice("");
    setItemPriceMode("one");
    setItemSizes([]);
    setItemSizesError(null);
    setItemCategory(categories[0]?.id || "");
    setItemTaxProfile("");
    setItemPacking("");
    setItemShortCode("");
    setItemShortCodeError(null);
    setItemPackingTouched(false);
    setItemPackingServerError(null);
    setItemImageFile(null);
    setItemImagePreview(null);
    setItemClearImage(false);
    setItemGroupIds([]);
    setItemGroupIdsSaved([]);
    setItemFormOpen(false);
  }

  function pickPriceMode(mode: PriceMode) {
    setItemPriceMode(mode);
    setItemSizesError(null);
    if (mode === "sizes" && itemSizes.length === 0) setItemSizes(starterSizeRows());
  }

  function changeSizeRow(key: string, change: Partial<SizeRow>) {
    setItemSizes((rows) => rows.map((r) => (r.key === key ? { ...r, ...change } : r)));
    setItemSizesError(null);
  }

  // Size dropdown: a name from the list, or "+ New size…" → a box for a name the list lacks.
  function pickSizeName(key: string, value: string) {
    if (value !== NEW_SIZE_CHOICE) {
      changeSizeRow(key, { name: value, typed: false });
      return;
    }
    changeSizeRow(key, { name: "", typed: true });
    requestAnimationFrame(() => document.getElementById(`isize-name-${key}`)?.focus());
  }

  function backToSizeList(key: string) {
    changeSizeRow(key, { name: "", typed: false });
    requestAnimationFrame(() => document.getElementById(`isize-name-${key}`)?.focus());
  }

  function removeSizeRow(key: string) {
    setItemSizes((rows) => rows.filter((r) => r.key !== key));
    setItemSizesError(null);
  }

  function addSizeRow() {
    const row = newSizeRow();
    setItemSizes((rows) => [...rows, row]);
    setItemSizesError(null);
    requestAnimationFrame(() => document.getElementById(`isize-name-${row.key}`)?.focus());
  }

  function onItemImagePick(file: File | null) {
    setItemClearImage(false);
    setItemImageFile(file);
    if (!file) {
      setItemImagePreview(null);
      return;
    }
    setItemImagePreview(URL.createObjectURL(file));
  }

  function resetCatForm() {
    setEditingCatId(null);
    setCatName("");
    setCatImageFile(null);
    setCatImagePreview(null);
    setCatClearImage(false);
    setCatFormOpen(false);
  }

  function onCatImagePick(file: File | null) {
    setCatClearImage(false);
    setCatImageFile(file);
    if (!file) {
      setCatImagePreview(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setCatImagePreview(url);
  }

  async function saveCategory(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      let categoryId = editingCatId;
      if (editingCatId) {
        await api(`/catalog/categories/${editingCatId}/`, {
          method: "PATCH",
          body: { name: catName.trim() },
        });
      } else {
        const created = await api<Category>("/catalog/categories/", {
          method: "POST",
          body: { name: catName.trim(), sort_order: categories.length },
        });
        categoryId = created.id;
      }

      if (categoryId && catClearImage && !catImageFile) {
        await api(`/catalog/categories/${categoryId}/image/`, { method: "DELETE" });
      } else if (categoryId && catImageFile) {
        const formData = new FormData();
        formData.append("image", catImageFile);
        await apiUpload(`/catalog/categories/${categoryId}/image/`, { formData });
      }

      resetCatForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Category failed");
    } finally {
      setBusy(false);
    }
  }

  async function deactivateCategory(cat: Category) {
    const ok = await confirm({
      title: `Remove category “${cat.name}” from the menu?`,
      body: "Soft delete — it can be restored later.",
      confirmLabel: "Remove category",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/catalog/categories/${cat.id}/`, { method: "DELETE" });
      if (editingCatId === cat.id) resetCatForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Category remove failed");
    } finally {
      setBusy(false);
    }
  }

  function startEditCategory(cat: Category) {
    setMenuTab("categories");
    setEditingCatId(cat.id);
    setCatName(cat.name);
    setCatImageFile(null);
    setCatImagePreview(cat.image_url || null);
    setCatClearImage(false);
    setCatFormOpen(true);
  }

  function openAddCategory() {
    setEditingCatId(null);
    setCatName("");
    setCatImageFile(null);
    setCatImagePreview(null);
    setCatClearImage(false);
    setCatFormOpen(true);
    setMenuTab("categories");
  }

  async function saveItem(e: FormEvent) {
    e.preventDefault();
    setItemPackingTouched(true);
    const itemSizesToSave = withListSpelling(itemSizes, variantNameOptions);
    if (itemPriceMode === "sizes") {
      setItemSizes(itemSizesToSave);
      const problem = sizeRowsProblem(itemSizesToSave);
      setItemSizesError(problem?.message ?? null);
      if (problem) {
        const at = problem.key ? `isize-${problem.field}-${problem.key}` : "isize-add";
        document.getElementById(at)?.focus();
        return;
      }
    }
    if (packingChargeError(itemPacking)) {
      document.getElementById("ipacking")?.focus();
      return;
    }
    const removing = removedSizeNames(editingItem, itemPriceMode, itemSizesToSave);
    if (removing.length > 0) {
      const ok = await confirm({
        title: `Remove ${removing.length === 1 ? "size" : "sizes"} ${removing.join(", ")}?`,
        body:
          itemPriceMode === "one"
            ? `“${itemName.trim()}” will sell at one price, ${formatCurrency(itemPrice || "0", editingItem?.currency_code || tenantCurrency())}.`
            : "Bills already made keep them.",
        confirmLabel: removing.length === 1 ? "Remove size" : "Remove sizes",
        danger: true,
      });
      if (!ok) return;
    }
    setBusy(true);
    setError(null);
    setItemPackingServerError(null);
    setItemShortCodeError(null);
    try {
      let itemId = editingItemId;
      if (itemPriceMode === "sizes") {
        for (const row of itemSizesToSave) if (!row.id) rememberVariantName(row.name);
      }
      // No cooking time / minutes: Superadmin → Cook times owns them (service-speed.md § 2).
      const fields = menuItemSaveBody({
        categoryId: itemCategory,
        name: itemName,
        basePrice: itemPrice,
        priceMode: itemPriceMode,
        sizes: itemSizesToSave,
        hadSizes: (editingItem?.variants.length ?? 0) > 0,
        taxOn,
        taxProfileId: itemTaxProfile,
        packing: itemPacking,
        shortCode: itemShortCode,
      });
      if (editingItemId) {
        await api(`/catalog/items/${editingItemId}/`, {
          method: "PATCH",
          body: fields,
        });
      } else {
        const created = await api<MenuItem>("/catalog/items/", {
          method: "POST",
          body: fields,
        });
        itemId = created.id;
      }

      if (itemId && itemClearImage && !itemImageFile) {
        await api(`/catalog/items/${itemId}/image/`, { method: "DELETE" });
      } else if (itemId && itemImageFile) {
        const formData = new FormData();
        formData.append("image", itemImageFile);
        await apiUpload(`/catalog/items/${itemId}/image/`, { formData });
      }
      if (itemId && !sameIds(itemGroupIds, itemGroupIdsSaved)) {
        await setItemModifierGroups(itemId, itemGroupIds);
      }

      resetItemForm();
      await load();
    } catch (err) {
      if (err instanceof ApiError) {
        // Field error on packing_charge shows under the field (the page error sits behind the drawer).
        const fieldErrs = fieldErrorsFrom(err.details);
        if (fieldErrs.packing_charge) setItemPackingServerError(fieldErrs.packing_charge);
        if (fieldErrs.short_code) {
          setItemShortCodeError(fieldErrs.short_code);
          document.getElementById("ishortcode")?.focus();
        }
        // A refused size list shows under the sizes ("Each size needs its own name", …).
        const sizeRowsRefused = typeof err.details === "object" && err.details !== null && "variants" in err.details;
        if (itemPriceMode === "sizes" && (err.code === "catalog_error" || sizeRowsRefused)) {
          setItemSizesError(err.code === "catalog_error" ? err.message : "Check the size names and prices.");
        }
      }
      setError(err instanceof ApiError ? err.message : "Item failed");
    } finally {
      setBusy(false);
    }
  }

  function startEditItem(item: MenuItem) {
    setMenuTab("items");
    setEditingItemId(item.id);
    setItemName(item.name);
    setItemPrice(item.base_price);
    setItemPriceMode(item.variants.length > 0 ? "sizes" : "one");
    setItemSizes(sizeRowsFrom(item));
    setItemSizesError(null);
    setItemCategory(item.category);
    setItemTaxProfile(item.tax_profile_id || "");
    setItemPacking(packingChargeInput(item));
    setItemShortCode(item.short_code ?? "");
    setItemShortCodeError(null);
    setItemPackingTouched(false);
    setItemPackingServerError(null);
    setItemImageFile(null);
    setItemImagePreview(item.image_url || null);
    setItemClearImage(false);
    // Every link (incl. removed/empty groups) so the PUT on save doesn't drop hidden ones.
    const linked = item.modifier_group_ids ?? (item.modifier_groups ?? []).map((g) => g.id);
    setItemGroupIds(linked);
    setItemGroupIdsSaved(linked);
    setItemFormOpen(true);
  }

  function openAddItem() {
    setEditingItemId(null);
    setItemName("");
    setItemPrice("");
    setItemPriceMode("one");
    setItemSizes([]);
    setItemSizesError(null);
    setItemCategory(categories[0]?.id || "");
    setItemTaxProfile("");
    setItemPacking("");
    setItemShortCode("");
    setItemShortCodeError(null);
    setItemPackingTouched(false);
    setItemPackingServerError(null);
    setItemImageFile(null);
    setItemImagePreview(null);
    setItemClearImage(false);
    setItemGroupIds([]);
    setItemGroupIdsSaved([]);
    setItemFormOpen(true);
    setMenuTab("items");
  }

  async function deactivateItem(item: MenuItem) {
    const ok = await confirm({
      title: `Remove “${item.name}” from the menu?`,
      body: "It disappears from the POS menu.",
      confirmLabel: "Remove item",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/catalog/items/${item.id}/`, { method: "DELETE" });
      if (editingItemId === item.id) resetItemForm();
      if (variantItemId === item.id) {
        setVariantItemId("");
        resetVariantForm();
      }
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Item remove failed");
    } finally {
      setBusy(false);
    }
  }

  /** Flip now, save, and roll back just these ids if the save fails. True when saved. */
  async function changeAvailability(
    isAvailable: boolean,
    scope: AvailabilityScope,
    ids: string[],
    itemName?: string,
  ): Promise<boolean> {
    const before = new Map(items.filter((i) => ids.includes(i.id)).map((i) => [i.id, !isUnavailable(i)]));
    setItems((prev) => applyAvailability(prev, ids, isAvailable));
    setPendingAvailIds((prev) => new Set([...prev, ...ids]));
    setError(null);
    setAvailNote(null);
    try {
      const res = await setItemsAvailability(isAvailable, scope);
      setItems((prev) => applyAvailability(prev, res.item_ids, isAvailable));
      if (itemName) {
        setAvailNote(isAvailable ? `${itemName} is available again.` : `${itemName} is not available now.`);
      } else if (res.updated === 0) {
        setAvailNote(`Already ${isAvailable ? "available" : "not available"} — nothing changed.`);
      } else {
        setAvailNote(`${plural(res.updated, "item")} marked ${isAvailable ? "available" : "not available"}.`);
      }
      return true;
    } catch (err) {
      setItems((prev) =>
        prev.map((i) => (before.has(i.id) ? { ...i, is_available: before.get(i.id) } : i)),
      );
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return false;
      }
      setError(err instanceof ApiError ? err.message : "Could not update availability");
      return false;
    } finally {
      setPendingAvailIds((prev) => {
        const next = new Set(prev);
        for (const id of ids) next.delete(id);
        return next;
      });
    }
  }

  function toggleItemAvailable(item: MenuItem, isAvailable: boolean) {
    void changeAvailability(isAvailable, { item_ids: [item.id] }, [item.id], item.name);
  }

  /** Promote switch (promote-item.md § Admin → Menu): flip now, save, roll back on failure. */
  async function toggleItemPromoted(item: MenuItem, promoted: boolean) {
    const before = item.promotion ?? null;
    setItems((prev) => applyPromotion(prev, item.id, promoted ? pendingPromotion() : null));
    setPendingPromoIds((prev) => new Set([...prev, item.id]));
    setError(null);
    setAvailNote(null);
    try {
      const res = await setItemPromoted(item.id, promoted);
      setItems((prev) => applyPromotion(prev, item.id, res.promotion ?? null));
      setAvailNote(promoteNote(item.name, res.promotion ?? null));
    } catch (err) {
      setItems((prev) => applyPromotion(prev, item.id, before));
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not change Promote");
    } finally {
      setPendingPromoIds((prev) => {
        const next = new Set(prev);
        next.delete(item.id);
        return next;
      });
    }
  }

  /** Whole menu, or the filtered category (the status filter only changes what is shown). */
  async function markAllShown(isAvailable: boolean) {
    const changing = catItems.filter((i) => isUnavailable(i) === isAvailable).length;
    if (!isAvailable) {
      const ok = await confirm({
        title: filterCategory ? `Mark all of “${filterCategory.name}” not available?` : "Mark the whole menu not available?",
        body: `${plural(changing, "item")} — the POS can't add them until you mark them available again.`,
        confirmLabel: "Mark not available",
        danger: true,
      });
      if (!ok) return;
    }
    setSelectedItemIds(new Set());
    await changeAvailability(
      isAvailable,
      filterCategory ? { category_id: filterCategory.id } : { all: true },
      catItems.map((i) => i.id),
    );
  }

  async function markSelected(isAvailable: boolean) {
    const ids = selectedVisible.map((i) => i.id);
    if (ids.length === 0) return;
    if (await changeAvailability(isAvailable, { item_ids: ids }, ids)) setSelectedItemIds(new Set());
  }

  function toggleItemSelected(id: string) {
    setSelectedItemIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleSelectAllShown() {
    setSelectedItemIds(allVisibleSelected ? new Set() : new Set(visibleItems.map((i) => i.id)));
  }

  function resetVariantForm() {
    setEditingVariantId(null);
    setVariantName("");
    setVariantPrice("");
    setVariantShare("1");
    setVariantShortName("");
    setVariantShortNameError(null);
  }

  function rememberVariantName(name: string) {
    const trimmed = name.trim();
    if (!trimmed) return;
    setCustomVariantNames((prev) => {
      const next = mergeVariantNames(prev, [trimmed]);
      saveStoredVariantNames(next);
      return next;
    });
  }

  function addVariantLabel(e: FormEvent) {
    e.preventDefault();
    const trimmed = newVariantLabel.trim();
    if (!trimmed) return;
    rememberVariantName(trimmed);
    setVariantName(trimmed);
    setNewVariantLabel("");
  }

  function removeVariantLabel(name: string) {
    setCustomVariantNames((prev) => {
      const next = prev.filter((n) => n.toLowerCase() !== name.toLowerCase());
      saveStoredVariantNames(next);
      return next;
    });
    if (variantName.toLowerCase() === name.toLowerCase()) setVariantName("");
  }

  const variantItem = items.find((i) => i.id === variantItemId) || null;

  const availableVariantNames = useMemo(() => {
    if (!variantItem || editingVariantId) return variantNameOptions;
    const used = new Set(variantItem.variants.map((v) => v.name.toLowerCase()));
    return variantNameOptions.filter((n) => !used.has(n.toLowerCase()));
  }, [editingVariantId, variantItem, variantNameOptions]);

  async function saveVariant(e: FormEvent) {
    e.preventDefault();
    if (!variantItemId || !variantName.trim()) return;
    setBusy(true);
    setError(null);
    try {
      rememberVariantName(variantName);
      const draft = { name: variantName, price: variantPrice, share: variantShare, shortName: variantShortName };
      if (editingVariantId) {
        await api(`/catalog/variants/${editingVariantId}/`, {
          method: "PATCH",
          body: variantSaveBody(draft),
        });
      } else {
        await api(`/catalog/items/${variantItemId}/variants/`, {
          method: "POST",
          body: variantSaveBody(draft, variantItem?.variants.length ?? 0),
        });
      }
      resetVariantForm();
      await load();
    } catch (err) {
      // A short name the server refuses shows under its box.
      const fieldErrs = err instanceof ApiError ? fieldErrorsFrom(err.details) : {};
      if (fieldErrs.short_name) {
        setVariantShortNameError(fieldErrs.short_name);
        document.getElementById("vshort")?.focus();
      }
      setError(err instanceof ApiError ? err.message : "Variant failed");
    } finally {
      setBusy(false);
    }
  }

  function startEditVariant(v: MenuItemVariant) {
    setMenuTab("variants");
    setEditingVariantId(v.id);
    setVariantName(v.name);
    setVariantPrice(v.price);
    setVariantShare(v.recipe_share ? String(Number(v.recipe_share)) : "1");
    setVariantShortName(v.short_name ?? "");
    setVariantShortNameError(null);
    document.getElementById("vname")?.focus({ preventScroll: true });
  }

  async function deactivateVariant(v: MenuItemVariant) {
    const ok = await confirm({
      title: `Remove size “${v.name}”?`,
      confirmLabel: "Remove size",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/catalog/variants/${v.id}/`, { method: "DELETE" });
      if (editingVariantId === v.id) resetVariantForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Variant remove failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {dialog}
      {error ? <div className="error">{error}</div> : null}
      <AdminTabs
        label="Menu sections"
        value={menuTab}
        onChange={setMenuTab}
        tabs={[
          { id: "items", label: "Items", count: items.length },
          { id: "categories", label: "Categories", count: categories.length },
          { id: "variants", label: "Variants", count: variantNameOptions.length },
          { id: "modifiers", label: "Modifiers", count: activeModifierGroups.length },
          { id: "notes", label: "Kitchen notes", count: activeKitchenNoteCount(kitchenNotes.notes) },
        ]}
      />
      <div className="admin-menu-workspace" data-menu-tab={menuTab}>
        <section className="panel admin-menu-categories" id="admin-add-category">
          <div className="admin-panel-head">
            <h2>Categories</h2>
            {categories.length > 0 ? (
              <AdminAction
                type="button"
                className="btn btn-primary"
                icon="plus"
                label="Add category"
                showLabel
                disabled={busy}
                onClick={openAddCategory}
              />
            ) : null}
          </div>
          {!loaded ? (
            <AdminListSkeleton />
          ) : categories.length === 0 ? (
            <AdminEmptyState
              icon="menu"
              title="No categories yet"
              description="Add a category first — then you can add menu items under it."
              actionLabel="Add category"
              onAction={openAddCategory}
            />
          ) : (
          <ul style={{ margin: "0 0 1rem", paddingLeft: 0, listStyle: "none" }}>
            {categories.map((c) => (
              <li
                key={c.id}
                style={{
                  display: "flex",
                  gap: "0.5rem",
                  alignItems: "center",
                  marginBottom: "0.45rem",
                  flexWrap: "wrap",
                }}
              >
                <AdminThumb
                  src={c.image_url}
                  className="admin-category-thumb"
                  fallback={
                    <span className="admin-category-thumb admin-category-thumb-empty" aria-hidden="true" />
                  }
                />
                <strong>{c.name}</strong>
                <span className="muted">· {c.slug}</span>
                <AdminAction
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={() => startEditCategory(c)}
                  icon="edit"
                  label={`Edit · ${c.name}`}
                />
                <AdminAction
                  type="button"
                  className="btn btn-danger"
                  disabled={busy}
                  onClick={() => void deactivateCategory(c)}
                  icon="trash"
                  label={`Remove · ${c.name}`}
                />
              </li>
            ))}
          </ul>
          )}
        </section>
        <section className="panel admin-menu-items">
          <div className="admin-panel-head">
            <h2>Menu items</h2>
            {unavailableTotal > 0 ? (
              <span className="admin-status" data-status="off">
                {unavailableTotal} not available
              </span>
            ) : null}
            {items.length > 0 ? (
              <AdminAction
                type="button"
                className="btn btn-primary"
                icon="plus"
                label="Add item"
                showLabel
                disabled={busy || categories.length === 0}
                onClick={openAddItem}
              />
            ) : null}
          </div>
          {!loaded ? (
            <AdminListSkeleton rows={6} />
          ) : items.length === 0 ? (
            <AdminEmptyState
              icon="menu"
              title="No menu items yet"
              description={
                categories.length === 0
                  ? "Add a category first, then add your first dish."
                  : "Add your first dish — price, category, and optional photo."
              }
              actionLabel={categories.length === 0 ? "Add category" : "Add item"}
              onAction={categories.length === 0 ? openAddCategory : openAddItem}
            />
          ) : (
            <>
            <div className="admin-availability-bar">
              <div className="admin-filter-bar admin-availability-filters">
                <select
                  aria-label="Category"
                  value={itemCatFilter}
                  onChange={(e) => {
                    setItemCatFilter(e.target.value);
                    setSelectedItemIds(new Set());
                  }}
                >
                  <option value="all">All categories</option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <div className="admin-availability-chips" role="group" aria-label="Show">
                  {AVAILABILITY_FILTERS.map((f) => {
                    const n =
                      f.id === "all"
                        ? catItems.length
                        : f.id === "available"
                          ? catCounts.available
                          : f.id === "unavailable"
                            ? catCounts.unavailable
                            : catCounts.promoted;
                    return (
                      <button
                        key={f.id}
                        type="button"
                        className={`${itemStatusFilter === f.id ? "btn btn-primary" : "btn btn-ghost"}${f.id === "promoted" ? " admin-promo-filter" : ""}`}
                        aria-pressed={itemStatusFilter === f.id}
                        onClick={() => {
                          setItemStatusFilter(f.id);
                          setSelectedItemIds(new Set());
                        }}
                      >
                        {f.label} ({n})
                      </button>
                    );
                  })}
                </div>
              </div>
              {canEditMenu ? (
                <div className="admin-availability-actions">
                  <AdminAction
                    type="button"
                    className="btn btn-danger"
                    icon="block"
                    label={filterCategory ? `Mark all ${filterCategory.name} not available` : "Mark all not available"}
                    showLabel
                    disabled={availSaving || catCounts.available === 0}
                    onClick={() => void markAllShown(false)}
                  />
                  <AdminAction
                    type="button"
                    className="btn btn-secondary"
                    icon="check"
                    label={filterCategory ? `Mark all ${filterCategory.name} available` : "Mark all available"}
                    showLabel
                    disabled={availSaving || catCounts.unavailable === 0}
                    onClick={() => void markAllShown(true)}
                  />
                </div>
              ) : null}
            </div>
            {canEditMenu && visibleItems.length > 0 ? (
              <div
                className={`admin-availability-selection${selectedVisible.length > 0 ? " has-selection" : ""}`}
                role="group"
                aria-label="Selected items"
              >
                <label className="admin-availability-check">
                  <input type="checkbox" checked={allVisibleSelected} onChange={toggleSelectAllShown} />
                  <span>{selectedVisible.length > 0 ? `${selectedVisible.length} selected` : "Select all shown"}</span>
                </label>
                {selectedVisible.length > 0 ? (
                  <>
                    <AdminAction
                      type="button"
                      className="btn btn-danger"
                      icon="block"
                      label="Not available"
                      showLabel
                      disabled={availSaving}
                      onClick={() => void markSelected(false)}
                    />
                    <AdminAction
                      type="button"
                      className="btn btn-secondary"
                      icon="check"
                      label="Available"
                      showLabel
                      disabled={availSaving}
                      onClick={() => void markSelected(true)}
                    />
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      icon="close"
                      label="Clear selection"
                      onClick={() => setSelectedItemIds(new Set())}
                    />
                  </>
                ) : null}
              </div>
            ) : null}
            <p className="muted admin-availability-note" role="status">
              {availNote ?? ""}
            </p>
            {visibleItems.length === 0 ? (
              <p className="muted">
                {itemStatusFilter === "unavailable"
                  ? "Everything here is available."
                  : itemStatusFilter === "available"
                    ? "Nothing here is available."
                    : itemStatusFilter === "promoted"
                      ? "Nothing here is promoted. Switch on Promote on a dish that must sell today."
                      : "No items in this category."}
              </p>
            ) : null}
            <div className="admin-card-grid admin-menu-card-grid" role="list" aria-label="Menu items">
              {visibleItems.map((item) => {
                const unavailable = isUnavailable(item);
                const savingThis = pendingAvailIds.has(item.id);
                const switchId = `avail-${item.id}`;
                const promoted = isPromotionOn(item.promotion);
                const promotingThis = pendingPromoIds.has(item.id);
                const promoteId = `promote-${item.id}`;
                const priceLabel =
                  item.variants.length > 0
                    ? item.variants
                        .map((v) => `${v.name} ${formatCurrency(v.price, item.currency_code)}`)
                        .join(" · ")
                    : formatCurrency(item.base_price, item.currency_code);
                return (
                  <article
                    key={item.id}
                    className={`admin-entity-card${editingItemId === item.id ? " is-editing" : ""}${variantItemId === item.id ? " is-selected" : ""}${unavailable ? " is-unavailable" : ""}${promoted ? " is-promoted" : ""}`}
                    data-status={unavailable ? "off" : undefined}
                    role="listitem"
                  >
                    <div className="admin-entity-card-top">
                      {canEditMenu ? (
                        <input
                          type="checkbox"
                          className="admin-menu-select"
                          checked={selectedItemIds.has(item.id)}
                          onChange={() => toggleItemSelected(item.id)}
                          aria-label={`Select ${item.name}`}
                        />
                      ) : null}
                      <AdminThumb
                        src={item.image_url}
                        className="admin-menu-item-thumb"
                        fallback={
                          <span className="admin-entity-card-icon" aria-hidden="true">
                            <AdminIcon name="menu" />
                          </span>
                        }
                      />
                      {unavailable ? (
                        <span className="admin-status" data-status="off">
                          Not available
                        </span>
                      ) : promoted ? (
                        <span className="admin-status" data-status="promoted">
                          Promoted
                        </span>
                      ) : (
                        <span className="admin-status" data-status={item.variants.length > 0 ? "reserved" : "active"}>
                          {item.variants.length > 0 ? `${item.variants.length} variants` : "one price"}
                        </span>
                      )}
                    </div>
                    <div className="admin-entity-card-body">
                      <strong className="admin-entity-card-title">{item.name}</strong>
                      <span className="admin-entity-card-subtitle">{item.category_name}</span>
                      <span className="admin-entity-card-meta">{priceLabel}</span>
                      {taxOn ? (
                        <span className="admin-entity-card-meta">Tax {item.tax_rate ?? "—"}%</span>
                      ) : null}
                      {hasPacking(itemPackingCharge(item)) ? (
                        <span className="admin-entity-card-meta">
                          Packing {formatCurrency(itemPackingCharge(item), item.currency_code)} per unit (parcel)
                        </span>
                      ) : null}
                      {item.modifier_groups?.length ? (
                        <span className="admin-entity-card-meta">
                          Asks: {item.modifier_groups.map((g) => g.name).join(", ")}
                        </span>
                      ) : null}
                    </div>
                    <div className="admin-availability-row">
                      <label className="plan-module-switch admin-availability-switch" htmlFor={switchId}>
                        <input
                          id={switchId}
                          type="checkbox"
                          role="switch"
                          checked={!unavailable}
                          disabled={!canEditMenu || savingThis}
                          aria-checked={!unavailable}
                          aria-label={`${item.name} available`}
                          onChange={(e) => toggleItemAvailable(item, e.target.checked)}
                        />
                        <span className="plan-module-switch-track" aria-hidden="true">
                          <span className="plan-module-switch-thumb" />
                        </span>
                        <span className="admin-availability-switch-label" aria-hidden="true">
                          {unavailable ? "Not available" : "Available"}
                        </span>
                      </label>
                    </div>
                    <div className="admin-promote-block">
                      <div className="admin-availability-row">
                        <label className="plan-module-switch admin-availability-switch admin-promote-switch" htmlFor={promoteId}>
                          <input
                            id={promoteId}
                            type="checkbox"
                            role="switch"
                            checked={promoted}
                            disabled={!canEditMenu || promotingThis}
                            aria-checked={promoted}
                            aria-label={`Promote ${item.name}`}
                            aria-describedby={promoted && item.promotion?.id ? `${promoteId}-since` : undefined}
                            onChange={(e) => void toggleItemPromoted(item, e.target.checked)}
                          />
                          <span className="plan-module-switch-track" aria-hidden="true">
                            <span className="plan-module-switch-thumb" />
                          </span>
                          <span className="admin-availability-switch-label" aria-hidden="true">
                            Promote
                          </span>
                        </label>
                      </div>
                      {promoted && item.promotion?.id ? (
                        <span className="admin-promote-since" id={`${promoteId}-since`}>
                          {promotionSinceLine(item.promotion)}
                          {unavailable ? " · shows on the POS once available" : ""}
                        </span>
                      ) : null}
                    </div>
                    <div className="admin-entity-card-actions">
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => {
                          setVariantItemId(item.id);
                          resetVariantForm();
                          setMenuTab("variants");
                          document.getElementById("vitem")?.focus({ preventScroll: true });
                        }}
                        icon="variants"
                        label={`Variants · ${item.name}`}
                      />
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => startEditItem(item)}
                        icon="edit"
                        label={`Edit · ${item.name}`}
                      />
                      <AdminAction
                        type="button"
                        className="btn btn-danger"
                        disabled={busy}
                        onClick={() => void deactivateItem(item)}
                        icon="trash"
                        label={`Remove · ${item.name}`}
                      />
                    </div>
                  </article>
                );
              })}
            </div>
            </>
          )}
        </section>
        <section className="panel admin-menu-variants">
          <h2>Variants</h2>
          <p className="muted">
            Add names once (Half / Full), then pick them from the dropdown for each dish.
          </p>

          <div className="admin-variant-library">
            <h3 className="admin-variant-library-title">Variant names</h3>
            <ul className="admin-variant-name-list">
              {variantNameOptions.map((name) => {
                const isCustom = customVariantNames.some((n) => n.toLowerCase() === name.toLowerCase());
                const isDefault = DEFAULT_VARIANT_NAMES.some((n) => n.toLowerCase() === name.toLowerCase());
                return (
                  <li key={name}>
                    <strong>{name}</strong>
                    {isCustom && !isDefault ? (
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => removeVariantLabel(name)}
                        icon="trash"
                        label={`Remove name · ${name}`}
                      />
                    ) : (
                      <span className="muted">{isDefault ? "built-in" : "in use"}</span>
                    )}
                  </li>
                );
              })}
            </ul>
            <form onSubmit={addVariantLabel} className="admin-variant-name-form">
              <div className="field">
                <label htmlFor="vlabel">New variant name</label>
                <input
                  id="vlabel"
                  value={newVariantLabel}
                  onChange={(e) => setNewVariantLabel(e.target.value)}
                  placeholder="Family pack"
                  required
                />
              </div>
              <AdminAction
                className="btn btn-secondary"
                type="submit"
                disabled={busy || !newVariantLabel.trim()}
                icon="plus"
                label="Add name"
                showLabel
              />
            </form>
          </div>

          <div className="field">
            <label htmlFor="vitem">Menu item</label>
            <select
              id="vitem"
              value={variantItemId}
              onChange={(e) => {
                setVariantItemId(e.target.value);
                resetVariantForm();
              }}
            >
              {items.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name}
                </option>
              ))}
            </select>
          </div>
          {variantItem ? (
            <div className="admin-table-region">
              <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
              <div className="admin-table-scroll" role="region" aria-label="Item variants" tabIndex={0}>
                <table className="table" style={{ marginBottom: "1rem" }}>
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Price</th>
                      {stockOn ? <th>Recipe share</th> : null}
                      <th className="admin-actions-heading">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {variantItem.variants.map((v) => (
                      <tr key={v.id}>
                        <td>{v.name}</td>
                        <td>{formatCurrency(v.price, v.currency_code || variantItem.currency_code)}</td>
                        {stockOn ? <td>× {v.recipe_share ? Number(v.recipe_share) : 1}</td> : null}
                        <td>
                          <div style={{ display: "flex", gap: "0.35rem" }}>
                            <AdminAction
                              type="button"
                              className="btn btn-ghost"
                              disabled={busy}
                              onClick={() => startEditVariant(v)}
                              icon="edit"
                              label={`Edit · ${v.name}`}
                            />
                            <AdminAction
                              type="button"
                              className="btn btn-danger"
                              disabled={busy}
                              onClick={() => void deactivateVariant(v)}
                              icon="trash"
                              label={`Remove · ${v.name}`}
                            />
                          </div>
                        </td>
                      </tr>
                    ))}
                    {variantItem.variants.length === 0 ? (
                      <tr>
                        <td colSpan={stockOn ? 4 : 3} className="muted">
                          No variants — sells at base{" "}
                          {formatCurrency(variantItem.base_price, variantItem.currency_code)}
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
          <form onSubmit={saveVariant}>
            <div className="field">
              <label htmlFor="vname">
                {editingVariantId ? "Edit variant" : "Variant"}
              </label>
              <select
                id="vname"
                value={variantName}
                onChange={(e) => setVariantName(e.target.value)}
                required
              >
                <option value="">Select variant</option>
                {editingVariantId && variantName && !availableVariantNames.some((n) => n.toLowerCase() === variantName.toLowerCase()) ? (
                  <option value={variantName}>{variantName}</option>
                ) : null}
                {(editingVariantId ? variantNameOptions : availableVariantNames).map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="vshort">Short name (optional)</label>
              <input
                id="vshort"
                autoComplete="off"
                maxLength={VARIANT_SHORT_NAME_MAX}
                value={variantShortName}
                onChange={(e) => {
                  setVariantShortName(e.target.value);
                  setVariantShortNameError(null);
                }}
                placeholder={variantShortNameFallback(variantName)}
                aria-invalid={variantShortNameError ? true : undefined}
                aria-describedby={variantShortNameError ? "vshort-err vshort-hint" : "vshort-hint"}
              />
              {variantShortNameError ? (
                <p id="vshort-err" className="error" role="alert" style={{ margin: 0 }}>
                  {variantShortNameError}
                </p>
              ) : null}
              <p id="vshort-hint" className="muted" style={{ margin: 0 }}>
                Up to {VARIANT_SHORT_NAME_MAX} letters. Printed on the bill, e.g. CHICKEN BIRIYANI (Q). Empty = first
                letter.
              </p>
            </div>
            <div className="field">
              <label htmlFor="vprice">Price ({currencySymbol(tenantCurrency())})</label>
              <input
                id="vprice"
                value={variantPrice}
                onChange={(e) => setVariantPrice(e.target.value)}
                placeholder="140.00"
                required
              />
            </div>
            {stockOn ? (
              <div className="field">
                <label htmlFor="vshare">Recipe share</label>
                <input
                  id="vshare"
                  inputMode="decimal"
                  autoComplete="off"
                  value={variantShare}
                  onChange={(e) => setVariantShare(e.target.value.replace(/[^\d.]/g, ""))}
                  placeholder="1"
                  aria-describedby="vshare-hint"
                />
                <p id="vshare-hint" className="muted" style={{ margin: 0 }}>
                  How much of the item&apos;s recipe one of this size uses: Quarter 0.25, Half 0.5, Full 1.
                  Used for stock and for profit per item in Reports.
                </p>
              </div>
            ) : null}
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <AdminAction
                className="btn btn-primary"
                type="submit"
                disabled={busy || !variantItemId || !variantName}
                icon={editingVariantId ? "save" : "plus"}
                label={editingVariantId ? "Save variant" : "Add variant"}
                showLabel
              />
              {editingVariantId ? (
                <AdminAction
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={resetVariantForm}
                  icon="close"
                  label="Cancel"
                />
              ) : null}
            </div>
          </form>
        </section>
        {menuTab === "modifiers" ? (
          <ModifierGroupsPanel
            groups={modifiers.groups}
            loadError={modifiers.error}
            currency={tenantCurrency()}
            canEdit={canEditMenu}
            onReload={() => void modifiers.reload()}
            onChanged={async () => {
              await Promise.all([modifiers.reload(), load()]);
            }}
          />
        ) : null}
        {menuTab === "notes" ? (
          <KitchenNotesPanel
            notes={kitchenNotes.notes}
            loadError={kitchenNotes.error}
            categories={categories}
            canEdit={canEditMenu}
            onReload={() => void kitchenNotes.reload()}
            onChanged={kitchenNotes.reload}
          />
        ) : null}
      </div>

      <AdminDrawer
        open={catFormOpen}
        title={editingCatId ? "Edit category" : "Add category"}
        onClose={resetCatForm}
      >
        <form id="admin-add-category-form" onSubmit={saveCategory}>
          <div className="field">
            <label htmlFor="cat">Name</label>
            <input
              id="cat"
              value={catName}
              onChange={(e) => setCatName(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label id="cat-image-label" htmlFor="cat-image">Image (optional)</label>
            <div className="admin-image-field" role="group" aria-labelledby="cat-image-label">
              <div className="admin-image-field-row">
                <div
                  className={`admin-image-field-preview${catImagePreview ? "" : " is-empty"}`}
                  aria-hidden={catImagePreview ? undefined : true}
                >
                  {catImagePreview ? (
                    <AdminThumb
                      src={catImagePreview}
                      fallback={
                        <>
                          <AdminIcon name="image" />
                          <span>Can&apos;t load image</span>
                        </>
                      }
                    />
                  ) : (
                    <>
                      <AdminIcon name="image" />
                      <span>No image</span>
                    </>
                  )}
                </div>
                <div className="admin-image-field-actions">
                  <label className="admin-file-btn">
                    <AdminIcon name="upload" />
                    <span>{catImagePreview ? "Change image" : "Upload image"}</span>
                    <input
                      id="cat-image"
                      className="admin-file-input"
                      type="file"
                      accept="image/jpeg,image/png,image/webp,image/gif"
                      disabled={busy}
                      onChange={(e) => onCatImagePick(e.target.files?.[0] ?? null)}
                    />
                  </label>
                  {catImagePreview || catClearImage ? (
                    <AdminAction
                      type="button"
                      className="btn btn-ghost admin-action-labeled"
                      showLabel
                      disabled={busy}
                      onClick={() => {
                        setCatImageFile(null);
                        setCatImagePreview(null);
                        setCatClearImage(Boolean(editingCatId));
                        const input = document.getElementById("cat-image") as HTMLInputElement | null;
                        if (input) input.value = "";
                      }}
                      icon="close"
                      label={catClearImage ? "Image will be removed on save" : "Remove image"}
                    />
                  ) : null}
                  <p className="muted">
                    JPEG, PNG, WebP or GIF · max 2 MB. Shown on guest menu categories.
                  </p>
                </div>
              </div>
            </div>
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction
              className="btn btn-primary"
              type="submit"
              disabled={busy}
              icon={editingCatId ? "save" : "plus"}
              label={editingCatId ? "Save category" : "Add category"}
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={resetCatForm}
              icon="close"
              label="Cancel"
              showLabel
            />
          </div>
        </form>
      </AdminDrawer>

      <AdminDrawer
        open={itemFormOpen}
        title={editingItemId ? "Edit menu item" : "Add menu item"}
        onClose={resetItemForm}
        wide
      >
        <form id="admin-add-item" onSubmit={saveItem}>
          <div className="field">
            <label htmlFor="icat">Category</label>
            <select
              id="icat"
              value={itemCategory}
              onChange={(e) => setItemCategory(e.target.value)}
              required
            >
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="iname">Name</label>
            <input
              id="iname"
              value={itemName}
              onChange={(e) => setItemName(e.target.value)}
              required
            />
          </div>
          <fieldset className="admin-price-mode">
            <legend>Price</legend>
            <div className="admin-price-mode-choice">
              <button
                type="button"
                className={itemPriceMode === "one" ? "btn btn-primary" : "btn btn-ghost"}
                aria-pressed={itemPriceMode === "one"}
                disabled={busy}
                onClick={() => pickPriceMode("one")}
              >
                One price
              </button>
              <button
                type="button"
                className={itemPriceMode === "sizes" ? "btn btn-primary" : "btn btn-ghost"}
                aria-pressed={itemPriceMode === "sizes"}
                disabled={busy}
                onClick={() => pickPriceMode("sizes")}
              >
                Sizes
              </button>
            </div>
          </fieldset>
          {itemPriceMode === "one" ? (
            <div className="field">
              <label htmlFor="iprice">Price ({currencySymbol(tenantCurrency())})</label>
              <input
                id="iprice"
                inputMode="decimal"
                autoComplete="off"
                value={itemPrice}
                onChange={(e) => setItemPrice(e.target.value)}
                placeholder="120.00"
                required
                aria-describedby={editingItem && editingItem.variants.length > 0 ? "iprice-hint" : undefined}
              />
              {editingItem && editingItem.variants.length > 0 ? (
                <p id="iprice-hint" className="muted" style={{ margin: 0 }}>
                  Saving removes the sizes {editingItem.variants.map((v) => v.name).join(", ")}.
                </p>
              ) : null}
            </div>
          ) : (
            <fieldset
              className="admin-size-rows"
              aria-label="Sizes"
              aria-describedby={itemSizesError ? "isizes-err isizes-hint" : "isizes-hint"}
            >
              {itemSizes.map((row, i) => (
                <div key={row.key} className="admin-size-row">
                  <div className="field">
                    <div className="admin-size-label">
                      <label htmlFor={`isize-name-${row.key}`}>Size {i + 1}</label>
                      {row.typed && !row.id ? (
                        <button
                          type="button"
                          className="admin-size-back"
                          disabled={busy}
                          onClick={() => backToSizeList(row.key)}
                        >
                          Pick from list
                        </button>
                      ) : null}
                    </div>
                    {row.id ? (
                      <input
                        id={`isize-name-${row.key}`}
                        value={row.name}
                        readOnly
                        className="admin-size-fixed-name"
                        title="Rename a size in the Variants tab"
                        disabled={busy}
                      />
                    ) : row.typed ? (
                      <input
                        id={`isize-name-${row.key}`}
                        autoComplete="off"
                        maxLength={64}
                        value={row.name}
                        placeholder="New size, e.g. Family"
                        disabled={busy}
                        onChange={(e) => changeSizeRow(row.key, { name: e.target.value })}
                      />
                    ) : (
                      <select
                        id={`isize-name-${row.key}`}
                        value={row.name}
                        disabled={busy}
                        onChange={(e) => pickSizeName(row.key, e.target.value)}
                      >
                        <option value="">Pick a size</option>
                        {sizeNameChoices(variantNameOptions, itemSizes, row.key).map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                        <option value={NEW_SIZE_CHOICE}>+ New size…</option>
                      </select>
                    )}
                  </div>
                  <div className="field">
                    <label htmlFor={`isize-price-${row.key}`}>Price ({currencySymbol(tenantCurrency())})</label>
                    <input
                      id={`isize-price-${row.key}`}
                      inputMode="decimal"
                      autoComplete="off"
                      value={row.price}
                      placeholder="0.00"
                      disabled={busy}
                      onChange={(e) => changeSizeRow(row.key, { price: e.target.value.replace(/[^\d.]/g, "") })}
                    />
                  </div>
                  <AdminAction
                    type="button"
                    className="btn btn-ghost"
                    icon="trash"
                    label={`Remove size · ${row.name.trim() || i + 1}`}
                    disabled={busy || itemSizes.length === 1}
                    onClick={() => removeSizeRow(row.key)}
                  />
                </div>
              ))}
              {itemSizesError ? (
                <p id="isizes-err" className="error" role="alert" style={{ margin: "0 0 .5rem" }}>
                  {itemSizesError}
                </p>
              ) : null}
              <AdminAction
                id="isize-add"
                type="button"
                className="btn btn-ghost"
                icon="plus"
                label="Add size"
                showLabel
                disabled={busy || itemSizes.length >= ITEM_SIZES_MAX}
                onClick={addSizeRow}
              />
              <p id="isizes-hint" className="muted" style={{ margin: ".35rem 0 0" }}>
                Each size has its own full price (Half 100, Full 180). Size not in the list? Pick + New size… at
                its end. Short name
                {stockOn ? " and recipe share" : ""}: Variants tab.
              </p>
            </fieldset>
          )}
          {taxOn ? (
            <div className="field">
              <label htmlFor="itax">Tax</label>
              <select
                id="itax"
                value={itemTaxProfile}
                onChange={(e) => setItemTaxProfile(e.target.value)}
              >
                <option value="">Shop default</option>
                {taxProfiles.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} ({t.rate_percent}%)
                    {t.is_default ? " · default" : ""}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <div className="field">
            <label htmlFor="ishortcode">Short code (optional)</label>
            <input
              id="ishortcode"
              autoComplete="off"
              maxLength={8}
              value={itemShortCode}
              onChange={(e) => {
                setItemShortCode(e.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase());
                setItemShortCodeError(null);
              }}
              placeholder="e.g. 12 or KM"
              disabled={busy}
              aria-invalid={itemShortCodeError ? true : undefined}
              aria-describedby={itemShortCodeError ? "ishortcode-err ishortcode-hint" : "ishortcode-hint"}
            />
            {itemShortCodeError ? (
              <p id="ishortcode-err" className="error" role="alert" style={{ margin: 0 }}>
                {itemShortCodeError}
              </p>
            ) : null}
            <p id="ishortcode-hint" className="muted" style={{ margin: 0 }}>
              Up to 8 letters or numbers. Typing it in Quick bill search finds this item first. Without one,
              the first letters of the name work too (“km” → Kanthari mandhi).
            </p>
          </div>
          <div className="field">
            <label htmlFor="ipacking">Packing charge (per unit, parcel orders)</label>
            <input
              id="ipacking"
              inputMode="decimal"
              autoComplete="off"
              value={itemPacking}
              onChange={(e) => {
                setItemPacking(e.target.value);
                setItemPackingServerError(null);
              }}
              onBlur={() => setItemPackingTouched(true)}
              placeholder="0"
              disabled={busy}
              aria-invalid={itemPackingError ? true : undefined}
              aria-describedby={itemPackingError ? "ipacking-err ipacking-hint" : "ipacking-hint"}
            />
            {itemPackingError ? (
              <p id="ipacking-err" className="error" role="alert" style={{ margin: 0 }}>
                {itemPackingError}
              </p>
            ) : null}
            <p id="ipacking-hint" className="muted" style={{ margin: 0 }}>
              In {currencySymbol(tenantCurrency())}, per box / cup — e.g. 5. Added to takeaway and parcel bills
              only when “Charge packing on parcel orders” is on (Settings → Shop profile). Blank or 0 = none.
            </p>
          </div>
          {activeModifierGroups.length > 0 ? (
            <ItemModifierGroupsField
              groups={activeModifierGroups}
              value={itemGroupIds}
              disabled={busy || !canEditMenu}
              onChange={setItemGroupIds}
            />
          ) : null}
          <div className="field">
            <label id="item-image-label" htmlFor="item-image">Image (optional)</label>
            <div className="admin-image-field" role="group" aria-labelledby="item-image-label">
              <div className="admin-image-field-row">
                <div
                  className={`admin-image-field-preview${itemImagePreview ? "" : " is-empty"}`}
                  aria-hidden={itemImagePreview ? undefined : true}
                >
                  {itemImagePreview ? (
                    <AdminThumb
                      src={itemImagePreview}
                      fallback={
                        <>
                          <AdminIcon name="image" />
                          <span>Can&apos;t load image</span>
                        </>
                      }
                    />
                  ) : (
                    <>
                      <AdminIcon name="image" />
                      <span>No image</span>
                    </>
                  )}
                </div>
                <div className="admin-image-field-actions">
                  <label className="admin-file-btn">
                    <AdminIcon name="upload" />
                    <span>{itemImagePreview ? "Change image" : "Upload image"}</span>
                    <input
                      id="item-image"
                      className="admin-file-input"
                      type="file"
                      accept="image/jpeg,image/png,image/webp,image/gif"
                      disabled={busy}
                      onChange={(e) => onItemImagePick(e.target.files?.[0] ?? null)}
                    />
                  </label>
                  {itemImagePreview || itemClearImage ? (
                    <AdminAction
                      type="button"
                      className="btn btn-ghost admin-action-labeled"
                      showLabel
                      disabled={busy}
                      onClick={() => {
                        setItemImageFile(null);
                        setItemImagePreview(null);
                        setItemClearImage(Boolean(editingItemId));
                        const input = document.getElementById("item-image") as HTMLInputElement | null;
                        if (input) input.value = "";
                      }}
                      icon="close"
                      label={itemClearImage ? "Image will be removed on save" : "Remove image"}
                    />
                  ) : null}
                  <p className="muted">
                    JPEG, PNG, WebP or GIF · max 2 MB. Best for guest / QR menu.
                  </p>
                </div>
              </div>
            </div>
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction
              className="btn btn-primary"
              type="submit"
              disabled={busy || !itemCategory}
              icon={editingItemId ? "save" : "plus"}
              label={editingItemId ? "Save item" : "Add item"}
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={resetItemForm}
              icon="close"
              label="Cancel"
              showLabel
            />
          </div>
        </form>
      </AdminDrawer>
    </>
  );
}

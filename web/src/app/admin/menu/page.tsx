"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminShell } from "@/components/admin/AdminShell";
import { AdminTabs } from "@/components/admin/AdminTabs";
import { ItemModifierGroupsField } from "@/components/admin/ItemModifierGroupsField";
import { KitchenNotesPanel } from "@/components/admin/KitchenNotesPanel";
import { ModifierGroupsPanel } from "@/components/admin/ModifierGroupsPanel";
import { api, apiUpload, ApiError } from "@/lib/admin/api";
import { activeKitchenNoteCount, useKitchenNotes } from "@/lib/admin/kitchenNotes";
import { sameIds, setItemModifierGroups, useModifierGroups } from "@/lib/admin/modifierGroups";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import type { Category, MenuItem, MenuItemVariant, TaxProfile } from "@/lib/admin/types";
import { currencySymbol, formatCurrency } from "@/lib/money";
import {
  hasPacking,
  itemPackingCharge,
  packingChargeError,
  packingChargeInput,
  packingChargeValue,
} from "@/lib/pos/packing";
import { fieldErrorsFrom } from "@/lib/shopProfile";
import { isManagerRole } from "@/lib/roles";
import { tenantCurrency } from "@/lib/tenantLocale";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";
import { stationCodeOptions, type PrintStation } from "@/lib/printing";

const DEFAULT_VARIANT_NAMES = ["Half", "Full", "Quarter", "Regular", "Small", "Large"];
const VARIANT_NAMES_KEY = "meelmate.admin.variant_names";

type MenuTab = "items" | "categories" | "variants" | "modifiers" | "notes";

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
  const [categories, setCategories] = useState<Category[]>([]);
  const [items, setItems] = useState<MenuItem[]>([]);
  const [taxProfiles, setTaxProfiles] = useState<TaxProfile[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [catName, setCatName] = useState("");
  const [editingCatId, setEditingCatId] = useState<string | null>(null);
  const [catFormOpen, setCatFormOpen] = useState(false);
  const [catImageFile, setCatImageFile] = useState<File | null>(null);
  const [catImagePreview, setCatImagePreview] = useState<string | null>(null);
  const [catClearImage, setCatClearImage] = useState(false);
  // KOT routing station code ("" = default kitchen) — print-jobs.md § Routing
  const [catStation, setCatStation] = useState("");
  const [printStations, setPrintStations] = useState<PrintStation[]>([]);

  const [itemName, setItemName] = useState("");
  const [itemPrice, setItemPrice] = useState("");
  const [itemCategory, setItemCategory] = useState("");
  const [itemTaxProfile, setItemTaxProfile] = useState("");
  // Per-unit packing charge on parcel orders (packing-charge.md); "" = 0.
  const [itemPacking, setItemPacking] = useState("");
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
  const itemPackingError = (itemPackingTouched ? packingChargeError(itemPacking) : null) || itemPackingServerError;
  // Preset kitchen notes (kitchen-notes.md § Admin UI).
  const kitchenNotes = useKitchenNotes(session.ready && Boolean(session.token));

  const [variantItemId, setVariantItemId] = useState("");
  const [variantName, setVariantName] = useState("");
  const [variantPrice, setVariantPrice] = useState("");
  const [editingVariantId, setEditingVariantId] = useState<string | null>(null);
  const [customVariantNames, setCustomVariantNames] = useState<string[]>([]);
  const [newVariantLabel, setNewVariantLabel] = useState("");
  const [menuTab, setMenuTab] = useState<MenuTab>("items");

  useEffect(() => {
    setCustomVariantNames(loadStoredVariantNames());
  }, []);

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
        api<Category[]>("/catalog/categories/"),
        api<MenuItem[]>("/catalog/items/"),
        api<TaxProfile[]>("/tax-profiles/"),
      ]);
      setCategories(cats);
      setItems(menu);
      setTaxProfiles(taxes);
      api<PrintStation[]>("/print-jobs/stations/")
        .then(setPrintStations)
        .catch(() => setPrintStations([]));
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
  }, [router]);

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
    setItemCategory(categories[0]?.id || "");
    setItemTaxProfile("");
    setItemPacking("");
    setItemPackingTouched(false);
    setItemPackingServerError(null);
    setItemImageFile(null);
    setItemImagePreview(null);
    setItemClearImage(false);
    setItemGroupIds([]);
    setItemGroupIdsSaved([]);
    setItemFormOpen(false);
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
    setCatStation("");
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
          body: { name: catName.trim(), print_station: catStation },
        });
      } else {
        const created = await api<Category>("/catalog/categories/", {
          method: "POST",
          body: { name: catName.trim(), sort_order: categories.length, print_station: catStation },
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
    setCatStation((cat as Category & { print_station?: string }).print_station || "");
    setCatImageFile(null);
    setCatImagePreview(cat.image_url || null);
    setCatClearImage(false);
    setCatFormOpen(true);
  }

  function openAddCategory() {
    setEditingCatId(null);
    setCatName("");
    setCatStation("");
    setCatImageFile(null);
    setCatImagePreview(null);
    setCatClearImage(false);
    setCatFormOpen(true);
    setMenuTab("categories");
  }

  async function saveItem(e: FormEvent) {
    e.preventDefault();
    setItemPackingTouched(true);
    if (packingChargeError(itemPacking)) {
      document.getElementById("ipacking")?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    setItemPackingServerError(null);
    try {
      let itemId = editingItemId;
      const fields = {
        category_id: itemCategory,
        name: itemName.trim(),
        base_price: itemPrice,
        tax_profile_id: itemTaxProfile || null,
        packing_charge: packingChargeValue(itemPacking),
      };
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
        const packingMsg = fieldErrorsFrom(err.details).packing_charge;
        if (packingMsg) setItemPackingServerError(packingMsg);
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
    setItemCategory(item.category);
    setItemTaxProfile(item.tax_profile_id || "");
    setItemPacking(packingChargeInput(item));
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
    setItemCategory(categories[0]?.id || "");
    setItemTaxProfile("");
    setItemPacking("");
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

  function resetVariantForm() {
    setEditingVariantId(null);
    setVariantName("");
    setVariantPrice("");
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
      if (editingVariantId) {
        await api(`/catalog/variants/${editingVariantId}/`, {
          method: "PATCH",
          body: { name: variantName.trim(), price: variantPrice },
        });
      } else {
        await api(`/catalog/items/${variantItemId}/variants/`, {
          method: "POST",
          body: {
            name: variantName.trim(),
            price: variantPrice,
            sort_order: variantItem?.variants.length ?? 0,
          },
        });
      }
      resetVariantForm();
      await load();
    } catch (err) {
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
    <AdminShell>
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
          {categories.length === 0 ? (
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
                {c.image_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={c.image_url}
                    alt=""
                    className="admin-category-thumb"
                  />
                ) : (
                  <span className="admin-category-thumb admin-category-thumb-empty" aria-hidden="true" />
                )}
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
          {items.length === 0 ? (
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
            <div className="admin-card-grid admin-menu-card-grid" role="list" aria-label="Menu items">
              {items.map((item) => {
                const priceLabel =
                  item.variants.length > 0
                    ? item.variants
                        .map((v) => `${v.name} ${formatCurrency(v.price, item.currency_code)}`)
                        .join(" · ")
                    : formatCurrency(item.base_price, item.currency_code);
                return (
                  <article
                    key={item.id}
                    className={`admin-entity-card${editingItemId === item.id ? " is-editing" : ""}${variantItemId === item.id ? " is-selected" : ""}`}
                    role="listitem"
                  >
                    <div className="admin-entity-card-top">
                      {item.image_url ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={item.image_url}
                          alt=""
                          className="admin-menu-item-thumb"
                        />
                      ) : (
                        <span className="admin-entity-card-icon" aria-hidden="true">
                          <AdminIcon name="menu" />
                        </span>
                      )}
                      <span className="admin-status" data-status={item.variants.length > 0 ? "reserved" : "active"}>
                        {item.variants.length > 0 ? `${item.variants.length} variants` : "base price"}
                      </span>
                    </div>
                    <div className="admin-entity-card-body">
                      <strong className="admin-entity-card-title">{item.name}</strong>
                      <span className="admin-entity-card-subtitle">{item.category_name}</span>
                      <span className="admin-entity-card-meta">{priceLabel}</span>
                      <span className="admin-entity-card-meta">Tax {item.tax_rate ?? "—"}%</span>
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
                      <th className="admin-actions-heading">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {variantItem.variants.map((v) => (
                      <tr key={v.id}>
                        <td>{v.name}</td>
                        <td>{formatCurrency(v.price, v.currency_code || variantItem.currency_code)}</td>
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
                        <td colSpan={3} className="muted">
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
              <label htmlFor="vprice">Price ({currencySymbol(tenantCurrency())})</label>
              <input
                id="vprice"
                value={variantPrice}
                onChange={(e) => setVariantPrice(e.target.value)}
                placeholder="140.00"
                required
              />
            </div>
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
          {printStations.length > 0 || catStation ? (
            <div className="field">
              <label htmlFor="cat-station">KOT printer station</label>
              <select
                id="cat-station"
                value={catStation}
                onChange={(e) => setCatStation(e.target.value)}
              >
                <option value="">Default kitchen</option>
                {stationCodeOptions(printStations).map((o) => (
                  <option key={o.code} value={o.code}>
                    {o.name}
                  </option>
                ))}
                {catStation && !printStations.some((st) => st.code === catStation) ? (
                  <option value={catStation}>{catStation} (no such station)</option>
                ) : null}
              </select>
              <span className="muted" style={{ fontSize: "0.85rem" }}>
                KOTs for this category print at this station. Manage stations in Printer.
              </span>
            </div>
          ) : null}
          <div className="field">
            <label id="cat-image-label" htmlFor="cat-image">Image (optional)</label>
            <div className="admin-image-field" role="group" aria-labelledby="cat-image-label">
              <div className="admin-image-field-row">
                <div
                  className={`admin-image-field-preview${catImagePreview ? "" : " is-empty"}`}
                  aria-hidden={catImagePreview ? undefined : true}
                >
                  {catImagePreview ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={catImagePreview} alt="" />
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
          <div className="field">
            <label htmlFor="iprice">Base price ({currencySymbol(tenantCurrency())})</label>
            <input
              id="iprice"
              value={itemPrice}
              onChange={(e) => setItemPrice(e.target.value)}
              placeholder="120.00"
              required
            />
          </div>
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
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={itemImagePreview} alt="" />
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
    </AdminShell>
  );
}

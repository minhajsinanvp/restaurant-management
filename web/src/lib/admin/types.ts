export type TableRow = {
  id: string;
  code: string;
  name: string;
  display_name: string;
  capacity: number;
  status: string;
  sort_order: number;
  is_active: boolean;
};

export type Category = {
  id: string;
  name: string;
  slug: string;
  sort_order: number;
  is_active: boolean;
  image_url?: string | null;
};

export type MenuItem = {
  id: string;
  category: string;
  category_name: string;
  name: string;
  base_price: string;
  currency_code: string;
  is_veg: boolean | null;
  tax_profile_id?: string | null;
  tax_rate?: string;
  is_active: boolean;
  image_url?: string | null;
  variants: MenuItemVariant[];
};

export type TaxProfile = {
  id: string;
  code: string;
  name: string;
  rate_percent: string;
  is_default: boolean;
  is_active: boolean;
};

export type MenuItemVariant = {
  id: string;
  name: string;
  price: string;
  currency_code?: string;
  is_active?: boolean;
  sort_order?: number;
};

export type StockItem = {
  id: string;
  name: string;
  sku: string;
  unit: string;
  qty_on_hand: string;
  reorder_level: string;
  cost_per_unit: string | null;
  currency_code: string;
  is_active: boolean;
  is_low_stock: boolean;
};

export type RecipeComponent = {
  id: string;
  menu_item: string;
  menu_item_name: string;
  stock_item: string;
  stock_item_name: string;
  stock_item_sku: string;
  qty_per_sale: string;
};

export type StockMovement = {
  id: string;
  stock_item: string;
  stock_item_name: string;
  stock_item_sku: string;
  stock_item_unit: string;
  kind: "receive" | "adjust" | "sale_deduct" | "waste" | string;
  qty_delta: string;
  qty_after: string;
  reason: string;
  request_id: string;
  created_at: string;
};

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
};

export type MenuItem = {
  id: string;
  category: string;
  category_name: string;
  name: string;
  base_price: string;
  currency_code: string;
  is_veg: boolean | null;
  is_active: boolean;
  variants: { id: string; name: string; price: string }[];
};

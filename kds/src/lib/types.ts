export type OrderLine = {
  id: string;
  name_snapshot: string;
  quantity: string;
  status: string;
  kitchen_note: string;
};

export type Order = {
  id: string;
  number: string;
  status: string;
  table_label: string;
  lines: OrderLine[];
  created_at: string;
};

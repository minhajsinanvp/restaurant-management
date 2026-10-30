import { redirect } from "next/navigation";

/** Old address of Admin → Open orders: it is now the Orders page's "Open now" tab. */
export default function OpenOrdersRedirect() {
  redirect("/admin/orders?tab=open");
}

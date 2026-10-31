/** Promote an item from Admin → Menu — docs/v2/types/promote-item.md § Write. */
import { promotePath, type PromoteResult } from "@/lib/menuPromotion";

import { api } from "./api";

/** Switch on (until the day end) or off; owner / manager only (others get 403). */
export function setItemPromoted(itemId: string, promoted: boolean) {
  return api<PromoteResult>(promotePath(itemId), { method: "POST", body: { promoted } });
}

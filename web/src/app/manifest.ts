import type { MetadataRoute } from "next";

import { PWA_BACKGROUND, PWA_ICONS, PWA_THEME_COLOR } from "@/lib/pwa/config";

/**
 * Web app manifest for the installable POS (docs/v2/types/pwa.md).
 * Served at /manifest.webmanifest and linked from every page (Next only supports one
 * file-based manifest, at the app root). Kitchen tablets use the "Kitchen display"
 * shortcut, which Android can pin as its own home-screen icon.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/pos",
    name: "MeelMate POS",
    short_name: "MeelMate POS",
    description: "Restaurant point of sale: floor, orders, bills and payments.",
    start_url: "/pos",
    scope: "/",
    display: "standalone",
    orientation: "any",
    background_color: PWA_BACKGROUND,
    theme_color: PWA_THEME_COLOR,
    categories: ["business", "food", "productivity"],
    lang: "en-IN",
    dir: "ltr",
    icons: [...PWA_ICONS],
    shortcuts: [
      { name: "Floor", short_name: "Floor", url: "/pos/floor" },
      { name: "Bills", short_name: "Bills", url: "/pos/bills" },
      { name: "Kitchen display", short_name: "KDS", url: "/kds" },
    ],
  };
}

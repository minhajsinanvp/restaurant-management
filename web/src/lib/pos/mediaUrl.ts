import { API_BASE } from "@/lib/pos/api";

/** Turn API media paths into a browser-loadable absolute URL. */
export function resolveMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed) return null;
  if (
    trimmed.startsWith("http://") ||
    trimmed.startsWith("https://") ||
    trimmed.startsWith("data:") ||
    trimmed.startsWith("blob:")
  ) {
    return trimmed;
  }
  const origin = API_BASE.replace(/\/api\/v1\/?$/, "");
  return trimmed.startsWith("/") ? `${origin}${trimmed}` : `${origin}/${trimmed}`;
}

const CATEGORY_SAMPLE_BY_SLUG: Record<string, string> = {
  breakfast: "/brand/category-samples/category-breakfast.png",
  starters: "/brand/category-samples/category-starters.png",
  mains: "/brand/category-samples/category-mains.png",
  "rice-meals": "/brand/category-samples/category-rice-meals.png",
  beverages: "/brand/category-samples/category-beverages.png",
  desserts: "/brand/category-samples/category-desserts.png",
};

export function categorySampleUrl(name: string): string | null {
  const slug = name
    .toLowerCase()
    .replace(/&/g, " ")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return CATEGORY_SAMPLE_BY_SLUG[slug] ?? null;
}

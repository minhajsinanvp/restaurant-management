// Shop public page helpers (docs/v2/types/shop-page.md): lib/shopPage.ts.
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  DEFAULT_SHOP_ACCENT,
  SHOP_BG_LIGHT,
  SHOP_SURFACE_DARK,
  categoryAnchor,
  contrastRatio,
  instagramError,
  instagramHandle,
  itemPrice,
  jsonLdScript,
  mapsUrlError,
  normalizeAccent,
  normalizeShopSlug,
  parseShopPage,
  publicPageChanges,
  publicPageDraft,
  publicPageDraftErrors,
  publicPageHref,
  publicPageServerErrors,
  resolveShopTarget,
  serverApiBase,
  shopCanonicalUrl,
  shopJsonLd,
  shopPageDescription,
  shopPageTitle,
  shopPlace,
  shopTheme,
  shopThemeVars,
  telHref,
  type ShopPageData,
} from "@/lib/shopPage";
import type { PublicPageSettings } from "@/lib/shopProfile";

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_TENANT_BASE_DOMAIN", "");
});

const PAGE: ShopPageData = {
  slug: "nutmug",
  name: "Nut Mug",
  tagline: "Tasty bites & fresh brews",
  about: "A garden café.\nGood food, better moods.",
  hours: "Every day · 4 pm – 12 am",
  instagram_handle: "_nut.mug_",
  instagram_url: "https://www.instagram.com/_nut.mug_/",
  maps_url: "https://www.google.com/maps/place/x",
  phone: "+91 98470 12345",
  address_lines: ["Vattamparambil (H), Kooriyad", "Valamboor - 679325"],
  fssai_license: "",
  currency_code: "INR",
  accent: "#7A3E1D",
  show_prices: true,
  categories: [
    {
      slug: "chaya-coffee",
      name: "Chaya & coffee",
      items: [
        {
          slug: "chaya",
          name: "Chaya",
          description: "Kerala glass tea",
          is_veg: true,
          price: "12.00",
          variants: [],
          image_url: null,
        },
        {
          slug: "samosa",
          name: "Samosa",
          description: "",
          is_veg: null,
          price: "10.00",
          variants: [
            { name: "Veg", price: "10.00" },
            { name: "Chicken", price: "12.50" },
          ],
          image_url: null,
        },
      ],
    },
  ],
};

describe("slug resolution", () => {
  it("normalizes a shop code and rejects anything unsafe for a header", () => {
    expect(normalizeShopSlug(" NutMug ")).toBe("nutmug");
    expect(normalizeShopSlug(["democafe", "x"])).toBe("democafe");
    expect(normalizeShopSlug("bad slug")).toBeNull();
    expect(normalizeShopSlug("-lead")).toBeNull();
    expect(normalizeShopSlug("a\r\nX-Evil: 1")).toBeNull();
    expect(normalizeShopSlug(undefined)).toBeNull();
    expect(normalizeShopSlug("x".repeat(64))).toBeNull();
  });

  it("prefers the shop host over ?slug=, and previews by ?slug= elsewhere", () => {
    expect(resolveShopTarget("nutmug.meelmate.in", "democafe")).toEqual({ slug: "nutmug", onShopHost: true });
    expect(resolveShopTarget("localhost:3000", "nutmug")).toEqual({ slug: "nutmug", onShopHost: false });
    expect(resolveShopTarget("meelmate.in", undefined)).toEqual({ slug: null, onShopHost: false });
    expect(resolveShopTarget("admin.meelmate.in", "nutmug")).toEqual({ slug: "nutmug", onShopHost: false });
    expect(resolveShopTarget(null, "Bad Slug")).toEqual({ slug: null, onShopHost: false });
  });

  it("builds the canonical URL only for a known tenant domain", () => {
    expect(shopCanonicalUrl("nutmug", "nutmug.meelmate.in")).toBe("https://nutmug.meelmate.in/");
    expect(shopCanonicalUrl("nutmug", "localhost:3000")).toBeNull();
    expect(shopCanonicalUrl("nutmug", null)).toBeNull();
  });
});

describe("serverApiBase", () => {
  it("uses the server-only override, then the public base, only when absolute", () => {
    expect(serverApiBase("http://api:8000/api/v1/", "https://api.meelmate.in/api/v1")).toBe(
      "http://api:8000/api/v1",
    );
    expect(serverApiBase(undefined, "https://api.meelmate.in/api/v1")).toBe("https://api.meelmate.in/api/v1");
    expect(serverApiBase("  ", "http://localhost:8000/api/v1")).toBe("http://localhost:8000/api/v1");
    expect(serverApiBase(undefined, "/api/v1")).toBeNull();
    expect(serverApiBase("/internal", "/api/v1")).toBeNull();
  });
});

describe("parseShopPage", () => {
  it("keeps a valid payload", () => {
    expect(parseShopPage(PAGE)).toEqual(PAGE);
  });

  it("fills defaults and drops unusable parts", () => {
    const parsed = parseShopPage({
      name: " Cafe ",
      accent: "red",
      maps_url: "javascript:alert(1)",
      instagram_url: "https://www.instagram.com/x/",
      show_prices: false,
      categories: [
        { slug: "empty", name: "Empty", items: [] },
        { slug: "c", name: "C", items: [{ name: "Tea", is_veg: "yes", variants: [{ name: "Big" }] }] },
      ],
    });
    expect(parsed).not.toBeNull();
    expect(parsed!.name).toBe("Cafe");
    expect(parsed!.accent).toBeNull();
    expect(parsed!.maps_url).toBeNull();
    expect(parsed!.instagram_url).toBe("https://www.instagram.com/x/");
    expect(parsed!.currency_code).toBe("INR");
    expect(parsed!.show_prices).toBe(false);
    expect(parsed!.categories).toHaveLength(1);
    expect(parsed!.categories[0].items[0]).toMatchObject({ is_veg: null, price: null, variants: [{ name: "Big", price: null }] });
  });

  it("rejects a payload without a name", () => {
    expect(parseShopPage(null)).toBeNull();
    expect(parseShopPage({ name: "" })).toBeNull();
  });
});

describe("menu display", () => {
  it("anchors categories by slug, falling back to position", () => {
    expect(categoryAnchor({ slug: "chaya-coffee" }, 0)).toBe("cat-chaya-coffee");
    expect(categoryAnchor({ slug: "Rice & Meals" }, 3)).toBe("cat-rice-meals");
    expect(categoryAnchor({ slug: "" }, 3)).toBe("cat-4");
  });

  it("formats prices with the shop currency and hides them when asked", () => {
    expect(itemPrice("140.00", "INR", true)).toBe("₹140");
    expect(itemPrice("12.50", "INR", true)).toBe("₹12.50");
    expect(itemPrice("10.00", "AED", true)).toMatch(/AED/);
    expect(itemPrice("10.00", "AED", true)).not.toMatch(/₹/);
    expect(itemPrice("140.00", "INR", false)).toBeNull();
    expect(itemPrice(null, "INR", true)).toBeNull();
  });

  it("derives the place, title and description", () => {
    expect(shopPlace(PAGE.address_lines)).toBe("Valamboor");
    expect(shopPlace(["12 MG Road", "Kochi"])).toBe("12 MG Road");
    expect(shopPlace([])).toBe("");
    expect(shopPageTitle(PAGE)).toBe("Nut Mug — Valamboor");
    expect(shopPageTitle({ name: "Cafe", address_lines: [] })).toBe("Cafe");
    expect(shopPageDescription(PAGE)).toBe("Tasty bites & fresh brews. A garden café. Good food, better moods.");
    expect(shopPageDescription({ name: "Cafe", tagline: "", about: "" })).toBe(
      "Cafe: menu, opening hours and directions.",
    );
    const long = shopPageDescription({ name: "Cafe", tagline: "", about: "word ".repeat(80) });
    expect(long.length).toBeLessThanOrEqual(160);
    expect(long.endsWith("…")).toBe(true);
  });

  it("builds a tel: link only for a dialable number", () => {
    expect(telHref("+91 98470 12345")).toBe("tel:+919847012345");
    expect(telHref("0487-2345678")).toBe("tel:04872345678");
    expect(telHref("")).toBeNull();
    expect(telHref("n/a")).toBeNull();
  });
});

describe("JSON-LD", () => {
  it("describes a schema.org Restaurant with address, links and menu offers", () => {
    const ld = shopJsonLd(PAGE, "https://nutmug.meelmate.in/");
    expect(ld).toMatchObject({
      "@context": "https://schema.org",
      "@type": "Restaurant",
      name: "Nut Mug",
      url: "https://nutmug.meelmate.in/",
      menu: "https://nutmug.meelmate.in/#menu",
      telephone: "+91 98470 12345",
      sameAs: ["https://www.instagram.com/_nut.mug_/"],
      hasMap: "https://www.google.com/maps/place/x",
      address: {
        "@type": "PostalAddress",
        streetAddress: "Vattamparambil (H), Kooriyad",
        addressLocality: "Valamboor",
        postalCode: "679325",
      },
    });
    const section = (ld.hasMenu as { hasMenuSection: { hasMenuItem: Record<string, unknown>[] }[] })
      .hasMenuSection[0];
    expect(section.hasMenuItem[0]).toMatchObject({
      name: "Chaya",
      suitableForDiet: "https://schema.org/VegetarianDiet",
      offers: { "@type": "Offer", price: "12.00", priceCurrency: "INR" },
    });
    expect(section.hasMenuItem[1].offers).toHaveLength(2);
  });

  it("omits url, phone and offers when not available", () => {
    const ld = shopJsonLd({ ...PAGE, phone: "", show_prices: false }, null);
    expect(ld.url).toBeUndefined();
    expect(ld.menu).toBeUndefined();
    expect(ld.telephone).toBeUndefined();
    const item = (ld.hasMenu as { hasMenuSection: { hasMenuItem: Record<string, unknown>[] }[] })
      .hasMenuSection[0].hasMenuItem[0];
    expect(item.offers).toBeUndefined();
  });

  it("escapes < so a name cannot close the script tag", () => {
    const out = jsonLdScript(shopJsonLd({ ...PAGE, name: "</script><script>alert(1)</script>" }, null));
    expect(out).not.toContain("<");
    expect(JSON.parse(out).name).toBe("</script><script>alert(1)</script>");
  });
});

describe("accent theme", () => {
  it("accepts only #RRGGBB", () => {
    expect(normalizeAccent("#7a3e1d")).toBe("#7A3E1D");
    expect(normalizeAccent(" #7A3E1D ")).toBe("#7A3E1D");
    expect(normalizeAccent("#7A3E1")).toBeNull();
    expect(normalizeAccent("red")).toBeNull();
    expect(normalizeAccent("")).toBeNull();
    expect(normalizeAccent(null)).toBeNull();
  });

  it("falls back to the default coffee brown", () => {
    expect(shopTheme(null).accent).toBe(DEFAULT_SHOP_ACCENT);
    expect(shopTheme("nope").accent).toBe(DEFAULT_SHOP_ACCENT);
    expect(shopThemeVars(null)["--shop-accent"]).toBe(DEFAULT_SHOP_ACCENT);
  });

  it.each(["#7A3E1D", "#6B3F24", "#FFD400", "#E07A1F", "#777777", "#000000", "#FFFFFF", "#1F6F8B", "#C0392B"])(
    "keeps AA contrast for %s",
    (accent) => {
      const t = shopTheme(accent);
      expect(contrastRatio(t.accentBg, t.onAccent)).toBeGreaterThanOrEqual(4.5);
      expect(contrastRatio(t.accentDeep, t.onAccent)).toBeGreaterThanOrEqual(contrastRatio(t.accentBg, t.onAccent));
      expect(contrastRatio(t.linkLight, SHOP_BG_LIGHT)).toBeGreaterThanOrEqual(4.5);
      expect(contrastRatio(t.linkDark, SHOP_SURFACE_DARK)).toBeGreaterThanOrEqual(4.5);
    },
  );

  it("keeps a dark accent as-is with white text, and puts dark text on a light accent", () => {
    expect(shopTheme("#7A3E1D")).toMatchObject({ accentBg: "#7A3E1D", onAccent: "#FFFFFF" });
    expect(shopTheme("#FFD400").onAccent).not.toBe("#FFFFFF");
    expect(shopTheme("#FFD400").accentBg).toBe("#FFD400");
  });
});

describe("admin editor helpers", () => {
  const saved: PublicPageSettings = {
    enabled: false,
    tagline: "Old",
    about: "",
    hours: "",
    instagram: "nutmug",
    maps_url: "",
    show_prices: true,
    accent: "",
  };

  it("cleans Instagram input like the server", () => {
    expect(instagramHandle("@_nut.mug_")).toBe("_nut.mug_");
    expect(instagramHandle("https://www.instagram.com/_nut.mug_/?hl=en")).toBe("_nut.mug_");
    expect(instagramHandle("instagram.com/shop")).toBe("shop");
    expect(instagramError("_nut.mug_")).toBeNull();
    expect(instagramError("")).toBeNull();
    expect(instagramError("bad handle!")).toMatch(/letters, numbers/);
    expect(instagramError("x".repeat(31))).not.toBeNull();
  });

  it("requires an https map link", () => {
    expect(mapsUrlError("")).toBeNull();
    expect(mapsUrlError("https://maps.app.goo.gl/abc")).toBeNull();
    expect(mapsUrlError("http://maps.app.goo.gl/abc")).toMatch(/https/);
    expect(mapsUrlError(`https://${"x".repeat(500)}`)).toMatch(/500/);
  });

  it("flags draft errors per field", () => {
    const draft = { ...publicPageDraft(saved), instagram: "no spaces", maps_url: "ftp://x", accent: "#12" };
    expect(Object.keys(publicPageDraftErrors(draft)).sort()).toEqual(["accent", "instagram", "maps_url"]);
    expect(publicPageDraftErrors(publicPageDraft(saved))).toEqual({});
    expect(publicPageDraftErrors({ ...publicPageDraft(saved), tagline: "x".repeat(121) }).tagline).toMatch(/120/);
  });

  it("sends only changed keys, cleaned the way the server stores them", () => {
    const base = publicPageDraft(saved);
    expect(publicPageChanges(base, base)).toEqual({});
    expect(publicPageChanges(base, { ...base, instagram: "@nutmug", tagline: " Old " })).toEqual({});
    expect(
      publicPageChanges(base, { ...base, tagline: "New", accent: "#7a3e1d", show_prices: false }),
    ).toEqual({ tagline: "New", accent: "#7A3E1D", show_prices: false });
  });

  it("maps server error keys back to fields", () => {
    expect(
      publicPageServerErrors({
        "public_page.instagram": "Instagram handle: letters…",
        "public_page.enabled": "Must be true or false",
        "public_page.colour": "Unknown setting",
      }),
    ).toEqual({
      fields: { instagram: "Instagram handle: letters…", enabled: "Must be true or false" },
      general: "Unknown setting",
    });
    expect(publicPageServerErrors({ public_page: "Must be an object" })).toEqual({
      fields: {},
      general: "Must be an object",
    });
  });

  it("links to the shop subdomain, or the local preview", () => {
    expect(publicPageHref("nutmug", "https://nutmug.meelmate.in")).toBe("https://nutmug.meelmate.in/");
    expect(publicPageHref("nutmug", null)).toBe("/shop?slug=nutmug");
  });
});

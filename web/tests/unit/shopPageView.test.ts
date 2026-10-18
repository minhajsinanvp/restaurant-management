// Shop public page markup (docs/v2/types/shop-page.md): components/shop/ShopPageView.tsx.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ShopPageView } from "@/components/shop/ShopPageView";
import type { ShopPageData } from "@/lib/shopPage";

const PAGE: ShopPageData = {
  slug: "nutmug",
  name: "Nut Mug",
  tagline: "Tasty bites & fresh brews",
  about: "A garden café.\nGood food, better moods.",
  hours: "Every day · 4 pm – 12 am",
  instagram_handle: "_nut.mug_",
  instagram_url: "https://www.instagram.com/_nut.mug_/",
  maps_url: "https://www.google.com/maps/place/x",
  phone: "",
  address_lines: ["Vattamparambil (H), Kooriyad", "Valamboor - 679325"],
  fssai_license: "11223344556677",
  currency_code: "INR",
  accent: "#7A3E1D",
  show_prices: true,
  categories: [
    {
      slug: "snacks",
      name: "Evening snacks",
      items: [
        {
          slug: "kilikkoodu",
          name: "Kilikkoodu",
          description: "Chicken nest",
          is_veg: false,
          price: "20.00",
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
            { name: "Chicken", price: "12.00" },
          ],
          image_url: "https://nutmug.meelmate.in/media/samosa.jpg",
        },
      ],
    },
  ],
};

function render(data: ShopPageData, canonicalUrl: string | null = null): Document {
  const html = renderToStaticMarkup(createElement(ShopPageView, { data, canonicalUrl }));
  return new DOMParser().parseFromString(`<!doctype html><body>${html}</body>`, "text/html");
}

describe("ShopPageView", () => {
  it("renders one h1, the landmarks and the hero actions that have data", () => {
    const doc = render(PAGE);
    expect(doc.querySelectorAll("h1")).toHaveLength(1);
    expect(doc.querySelector("h1")?.textContent).toBe("Nut Mug");
    expect(doc.querySelector("header")).not.toBeNull();
    expect(doc.querySelector("main")).not.toBeNull();
    expect(doc.querySelector("footer")).not.toBeNull();
    const actions = [...doc.querySelectorAll(".shop-actions a")].map((a) => a.textContent);
    expect(actions).toEqual([
      "See menu",
      "Directions (opens in a new tab)",
      "Instagram (opens in a new tab)",
    ]);
    // No phone → no Call button.
    expect(doc.querySelector('a[href^="tel:"]')).toBeNull();
    for (const a of doc.querySelectorAll('a[target="_blank"]')) {
      expect(a.getAttribute("rel")).toContain("noopener");
    }
  });

  it("sets the accent as CSS custom properties", () => {
    const style = render(PAGE).querySelector<HTMLElement>(".shop-page")?.getAttribute("style") ?? "";
    expect(style).toContain("--shop-accent:#7A3E1D");
    expect(style).toContain("--shop-on-accent:#FFFFFF");
  });

  it("lists categories as chips and items with formatted prices, options and marks", () => {
    const doc = render(PAGE);
    expect(doc.querySelector('.shop-chip[href="#cat-snacks"]')?.textContent).toBe("Evening snacks");
    expect(doc.getElementById("cat-snacks")?.tagName).toBe("H3");
    const rows = doc.querySelectorAll(".shop-item");
    expect(rows[0].querySelector(".shop-item__price")?.textContent).toBe("₹20");
    expect(rows[0].querySelector('[role="img"]')?.getAttribute("aria-label")).toBe("Non-vegetarian");
    // Options replace the base price.
    expect(rows[1].querySelector(".shop-item__price")).toBeNull();
    expect([...rows[1].querySelectorAll(".shop-variant")].map((v) => v.textContent)).toEqual([
      "Veg₹10",
      "Chicken₹12",
    ]);
    const img = rows[1].querySelector("img");
    expect(img?.getAttribute("alt")).toBe("Samosa");
    expect(img?.getAttribute("loading")).toBe("lazy");
  });

  it("hides every price when show_prices is false", () => {
    const doc = render({
      ...PAGE,
      show_prices: false,
      categories: PAGE.categories.map((c) => ({
        ...c,
        items: c.items.map((i) => ({ ...i, price: null, variants: i.variants.map((v) => ({ ...v, price: null })) })),
      })),
    });
    expect(doc.body.textContent).not.toMatch(/₹/);
    expect(doc.querySelectorAll(".shop-variant")).toHaveLength(2);
  });

  it("shows an empty menu state without the See menu button", () => {
    const doc = render({ ...PAGE, categories: [] });
    expect(doc.querySelector(".shop-empty")).not.toBeNull();
    expect(doc.querySelector('.shop-actions a[href="#menu"]')).toBeNull();
    expect(doc.querySelector(".shop-chips")).toBeNull();
  });

  it("shows visit details, FSSAI and the staff login + MeelMate links", () => {
    const doc = render(PAGE);
    expect(doc.querySelector("address")?.textContent).toContain("Valamboor - 679325");
    expect(doc.querySelector(".shop-fssai")?.textContent).toBe("FSSAI Lic. No. 11223344556677");
    expect(doc.querySelector('footer a[href="/admin/login"]')?.textContent).toBe("Staff login");
    expect(doc.querySelector('footer a[href="https://meelmate.in"]')?.textContent).toBe("MeelMate");
  });

  it("embeds Restaurant JSON-LD with the canonical URL", () => {
    const doc = render(PAGE, "https://nutmug.meelmate.in/");
    const ld = JSON.parse(doc.querySelector('script[type="application/ld+json"]')?.textContent ?? "{}");
    expect(ld["@type"]).toBe("Restaurant");
    expect(ld.url).toBe("https://nutmug.meelmate.in/");
    expect(ld.sameAs).toEqual(["https://www.instagram.com/_nut.mug_/"]);
  });
});

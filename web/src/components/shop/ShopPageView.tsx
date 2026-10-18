import Link from "next/link";
import type { CSSProperties } from "react";

import {
  jsonLdScript,
  shopJsonLd,
  shopPlace,
  shopThemeVars,
  telHref,
  type ShopPageData,
} from "@/lib/shopPage";

import { ShopIcon } from "./ShopIcon";
import { ShopMenu } from "./ShopMenu";

const NEW_TAB = <span className="shop-sr"> (opens in a new tab)</span>;

/**
 * Shop public page body (docs/v2/types/shop-page.md): hero, about, menu, visit us, footer.
 * Server-rendered, no client JS. `canonicalUrl` is set only on the shop's own subdomain.
 */
export function ShopPageView({ data, canonicalUrl }: { data: ShopPageData; canonicalUrl: string | null }) {
  const place = shopPlace(data.address_lines);
  const tel = telHref(data.phone);
  const hasMenu = data.categories.length > 0;
  const hasVisit =
    data.address_lines.length > 0 || !!data.hours || !!tel || !!data.instagram_url || !!data.maps_url;

  return (
    <div className="shop-page" style={shopThemeVars(data.accent) as CSSProperties}>
      <script
        type="application/ld+json"
        // A JSON data block (never executed); `<` is escaped by jsonLdScript.
        dangerouslySetInnerHTML={{ __html: jsonLdScript(shopJsonLd(data, canonicalUrl)) }}
      />

      <header className="shop-hero">
        <div className="shop-wrap shop-hero__inner">
          {place ? <p className="shop-hero__place">{place}</p> : null}
          <h1 className="shop-hero__name">{data.name}</h1>
          {data.tagline ? <p className="shop-hero__tagline">{data.tagline}</p> : null}
          {data.hours ? (
            <p className="shop-hero__hours">
              <ShopIcon name="clock" size={18} />
              <span>
                <span className="shop-sr">Open: </span>
                {data.hours}
              </span>
            </p>
          ) : null}
          <div className="shop-actions">
            {hasMenu ? (
              <a className="shop-btn shop-btn--primary" href="#menu">
                <ShopIcon name="menu" />
                See menu
              </a>
            ) : null}
            {data.maps_url ? (
              <a className="shop-btn" href={data.maps_url} target="_blank" rel="noopener noreferrer">
                <ShopIcon name="pin" />
                Directions
                {NEW_TAB}
              </a>
            ) : null}
            {data.instagram_url ? (
              <a className="shop-btn" href={data.instagram_url} target="_blank" rel="noopener noreferrer">
                <ShopIcon name="instagram" />
                Instagram
                {NEW_TAB}
              </a>
            ) : null}
            {tel ? (
              <a className="shop-btn" href={tel}>
                <ShopIcon name="phone" />
                Call<span className="shop-sr"> {data.phone}</span>
              </a>
            ) : null}
          </div>
        </div>
      </header>

      <main className="shop-main">
        {data.about ? (
          <section className="shop-wrap shop-about" aria-labelledby="shop-about-title">
            <h2 id="shop-about-title" className="shop-h2">
              About us
            </h2>
            <p className="shop-about__text">{data.about}</p>
          </section>
        ) : null}

        <ShopMenu data={data} />

        {hasVisit || data.fssai_license ? (
          <section id="visit" className="shop-visit" aria-labelledby="shop-visit-title">
            <div className="shop-wrap">
              <h2 id="shop-visit-title" className="shop-h2">
                Visit us
              </h2>
              <div className="shop-visit__grid">
                {data.address_lines.length || data.maps_url ? (
                  <div className="shop-card">
                    <h3 className="shop-card__title">Find us</h3>
                    {data.address_lines.length ? (
                      <address className="shop-address">
                        <strong>{data.name}</strong>
                        {data.address_lines.map((line, i) => (
                          <span key={`${line}-${i}`}>{line}</span>
                        ))}
                      </address>
                    ) : null}
                    {data.maps_url ? (
                      <a className="shop-link" href={data.maps_url} target="_blank" rel="noopener noreferrer">
                        <ShopIcon name="pin" size={18} />
                        Get directions
                        {NEW_TAB}
                      </a>
                    ) : null}
                  </div>
                ) : null}
                {data.hours ? (
                  <div className="shop-card">
                    <h3 className="shop-card__title">Opening hours</h3>
                    <p className="shop-card__big">{data.hours}</p>
                  </div>
                ) : null}
                {tel || data.instagram_url ? (
                  <div className="shop-card">
                    <h3 className="shop-card__title">Say hello</h3>
                    <ul className="shop-contact">
                      {tel ? (
                        <li>
                          <a className="shop-link" href={tel}>
                            <ShopIcon name="phone" size={18} />
                            {data.phone}
                          </a>
                        </li>
                      ) : null}
                      {data.instagram_url ? (
                        <li>
                          <a
                            className="shop-link"
                            href={data.instagram_url}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            <ShopIcon name="instagram" size={18} />@{data.instagram_handle ?? "instagram"}
                            <span className="shop-sr"> on Instagram (opens in a new tab)</span>
                          </a>
                        </li>
                      ) : null}
                    </ul>
                  </div>
                ) : null}
              </div>
              {data.fssai_license ? (
                <p className="shop-fssai">FSSAI Lic. No. {data.fssai_license}</p>
              ) : null}
            </div>
          </section>
        ) : null}
      </main>

      <footer className="shop-footer">
        <div className="shop-wrap shop-footer__inner">
          <p className="shop-footer__name">{data.name}</p>
          <Link className="shop-footer__link" href="/admin/login" prefetch={false}>
            Staff login
          </Link>
          <p className="shop-footer__powered">
            Powered by{" "}
            <a className="shop-footer__link" href="https://meelmate.in">
              MeelMate
            </a>
          </p>
        </div>
      </footer>
    </div>
  );
}

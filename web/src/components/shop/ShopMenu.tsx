import { categoryAnchor, itemPrice, type ShopPageData, type ShopPageItem } from "@/lib/shopPage";

import { VegMark } from "./VegMark";

function MenuItemRow({
  item,
  currency,
  showPrices,
  reserveMark,
}: {
  item: ShopPageItem;
  currency: string;
  showPrices: boolean;
  reserveMark: boolean;
}) {
  // With options ("Half", "Full") the option prices replace the base price, as on the POS.
  const price = item.variants.length ? null : itemPrice(item.price, currency, showPrices);
  return (
    <li className={`shop-item${reserveMark ? " has-mark" : ""}`}>
      <div className="shop-item__body">
        <p className="shop-item__line">
          {item.is_veg === null ? (
            reserveMark ? <span className="shop-veg shop-veg--none" aria-hidden="true" /> : null
          ) : (
            <VegMark isVeg={item.is_veg} />
          )}
          <span className="shop-item__name">{item.name}</span>
          {price ? (
            <>
              <span className="shop-item__leader" aria-hidden="true" />
              <span className="shop-item__price">{price}</span>
            </>
          ) : null}
        </p>
        {item.description ? <p className="shop-item__desc">{item.description}</p> : null}
        {item.variants.length ? (
          <ul className="shop-item__variants" aria-label={`${item.name} options`}>
            {item.variants.map((v, i) => {
              const vp = itemPrice(v.price, currency, showPrices);
              return (
                <li key={`${v.name}-${i}`} className="shop-variant">
                  <span>{v.name}</span>
                  {vp ? <span className="shop-variant__price">{vp}</span> : null}
                </li>
              );
            })}
          </ul>
        ) : null}
      </div>
      {item.image_url ? (
        <div className="shop-item__thumb">
          {/* eslint-disable-next-line @next/next/no-img-element -- API media URL; no optimiser round trip on a public page */}
          <img src={item.image_url} alt={item.name} width={88} height={88} loading="lazy" decoding="async" />
        </div>
      ) : null}
    </li>
  );
}

/** View-only menu: sticky category chips (plain anchors) and item rows. */
export function ShopMenu({ data }: { data: ShopPageData }) {
  const { categories, currency_code: currency, show_prices: showPrices } = data;
  const items = categories.flatMap((c) => c.items);
  const hasVeg = items.some((i) => i.is_veg === true);
  const hasNonVeg = items.some((i) => i.is_veg === false);
  const reserveMark = hasVeg || hasNonVeg;

  return (
    <section id="menu" className="shop-menu" aria-labelledby="shop-menu-title">
      <div className="shop-wrap shop-menu__head">
        <h2 id="shop-menu-title" className="shop-h2">
          Menu
        </h2>
        {reserveMark ? (
          <p className="shop-legend">
            {hasVeg ? (
              <span className="shop-legend__item">
                <span className="shop-veg shop-veg--veg" aria-hidden="true" /> Veg
              </span>
            ) : null}
            {hasNonVeg ? (
              <span className="shop-legend__item">
                <span className="shop-veg shop-veg--nonveg" aria-hidden="true" /> Non-veg
              </span>
            ) : null}
          </p>
        ) : null}
      </div>

      {categories.length === 0 ? (
        <div className="shop-wrap">
          <p className="shop-empty">Our menu is on its way. Ask at the counter for what’s cooking today.</p>
        </div>
      ) : (
        <>
          <nav className="shop-chips" aria-label="Menu sections">
            <ul className="shop-chips__list">
              {categories.map((c, i) => (
                <li key={categoryAnchor(c, i)}>
                  <a className="shop-chip" href={`#${categoryAnchor(c, i)}`}>
                    {c.name}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          <div className="shop-wrap">
            {!showPrices ? <p className="shop-menu__note">Ask us for today’s prices.</p> : null}
            {categories.map((c, i) => {
              const anchor = categoryAnchor(c, i);
              return (
                <section key={anchor} className="shop-cat" aria-labelledby={anchor}>
                  <h3 id={anchor} className="shop-cat__title">
                    {c.name}
                  </h3>
                  <ul className="shop-items">
                    {c.items.map((item, j) => (
                      <MenuItemRow
                        key={`${item.slug || item.name}-${j}`}
                        item={item}
                        currency={currency}
                        showPrices={showPrices}
                        reserveMark={reserveMark}
                      />
                    ))}
                  </ul>
                </section>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}

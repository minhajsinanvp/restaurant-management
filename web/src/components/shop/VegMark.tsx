/**
 * Indian food-type mark: green square with a dot (veg), brown square with a triangle
 * (non-veg, FSSAI 2022 style). Nothing when the item has no veg flag.
 */
export function VegMark({ isVeg }: { isVeg: boolean | null }) {
  if (isVeg === null) return null;
  const label = isVeg ? "Vegetarian" : "Non-vegetarian";
  return (
    <span
      className={`shop-veg ${isVeg ? "shop-veg--veg" : "shop-veg--nonveg"}`}
      role="img"
      aria-label={label}
      title={label}
    />
  );
}

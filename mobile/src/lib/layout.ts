import { useMemo } from "react";
import { useWindowDimensions } from "react-native";
import { space } from "../theme";

/** Tablet when shortest side ≥ 600 (common Android tablet threshold). */
export function useLayoutScale() {
  const { width, height } = useWindowDimensions();
  return useMemo(() => {
    const shortest = Math.min(width, height);
    const isTablet = shortest >= 600;
    const scale = isTablet ? 1.2 : 1;
    const s = (n: number) => Math.round(n * scale);
    return {
      isTablet,
      scale,
      tap: s(space.tap),
      tapLg: s(space.tapLg),
      title: s(20),
      body: s(15),
      meta: s(13),
      /** Back chevron — large enough for fast floor thumb taps */
      backGlyph: s(32),
      backTap: s(52),
      gutter: s(space.gutter),
      margin: s(space.margin),
      list: s(space.list),
      radius: s(space.radius),
      tabIcon: s(24),
      tabBarBase: s(56),
    };
  }, [width, height]);
}

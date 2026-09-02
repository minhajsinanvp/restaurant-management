import { RefreshControl, type RefreshControlProps } from "react-native";
import { colors } from "../theme";

/** Standard pull-to-refresh for staff screens (iOS + Android). */
export function AppRefreshControl(props: RefreshControlProps) {
  return (
    <RefreshControl
      tintColor={colors.primary}
      colors={[colors.primary]}
      progressBackgroundColor={colors.surfaceHigh}
      {...props}
    />
  );
}

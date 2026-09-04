import { Image, StyleSheet, type ImageStyle, type StyleProp } from "react-native";

const LOGO = require("../../assets/app-icon-1024-round.png");

type BrandLogoProps = {
  size?: number;
  style?: StyleProp<ImageStyle>;
};

export function BrandLogo({ size = 40, style }: BrandLogoProps) {
  return (
    <Image
      source={LOGO}
      accessibilityLabel="MeelMate"
      style={[styles.logo, { width: size, height: size, borderRadius: size / 2 }, style]}
    />
  );
}

const styles = StyleSheet.create({
  logo: {
    resizeMode: "cover",
    backgroundColor: "#000",
  },
});

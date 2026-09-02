/** Big Day Waiter / Stitch design tokens */
export const colors = {
  bg: "#131313",
  surface: "#131313",
  surfaceLow: "#1b1b1b",
  surfaceContainer: "#1f1f1f",
  surfaceHigh: "#2a2a2a",
  surfaceHighest: "#353535",
  surfaceLowest: "#0e0e0e",
  onSurface: "#e2e2e2",
  onSurfaceVariant: "#d1c5b6",
  outline: "#998f82",
  outlineVariant: "#4d463b",
  primary: "#e3c28e",
  primaryContainer: "#c4a574",
  onPrimary: "#412d06",
  onPrimaryContainer: "#503b13",
  tertiaryContainer: "#9baacb",
  onTertiaryContainer: "#303f5a",
  error: "#ffb4ab",
  errorContainer: "#93000a",
  onErrorContainer: "#ffdad6",
  /** Positive / served */
  success: "#8fd4a0",
  successContainer: "#1e3a28",
  onSuccess: "#062014",
  onSuccessContainer: "#b7f0c5",
  // legacy aliases used by older screens
  elev: "#1b1b1b",
  cream: "#e2e2e2",
  gold: "#c4a574",
  goldSoft: "#e3c28e",
  /** Bright favourite / special star — high contrast */
  star: "#f5b942",
  starOn: "#ffd666",
  mute: "#d1c5b6",
  line: "#4d463b",
  free: "#1b1b1b",
  busy: "#1a1a1a",
};

/** 8pt spacing scale */
export const space = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
  /** @deprecated use sm */
  unit: 8,
  gutter: 16,
  margin: 20,
  tap: 48,
  /** POS-friendly primary control height */
  tapLg: 56,
  /** Extra press padding around controls for fast thumb taps */
  hitSlop: { top: 12, bottom: 12, left: 12, right: 12 } as const,
  radius: 12,
  /** Gap between list cards / tiles */
  list: 12,
};

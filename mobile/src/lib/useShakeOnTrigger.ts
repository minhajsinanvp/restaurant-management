import { useEffect, useRef } from "react";
import { Animated } from "react-native";

/** Horizontal shake while `active`. Continuous = soft repeat until off. */
export function useShakeOnTrigger(active: boolean, continuous = false) {
  const x = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (!active) {
      x.setValue(0);
      return;
    }

    const burst = Animated.sequence([
      Animated.timing(x, { toValue: continuous ? 5 : 8, duration: 45, useNativeDriver: true }),
      Animated.timing(x, { toValue: continuous ? -5 : -8, duration: 45, useNativeDriver: true }),
      Animated.timing(x, { toValue: continuous ? 4 : 6, duration: 45, useNativeDriver: true }),
      Animated.timing(x, { toValue: continuous ? -4 : -6, duration: 45, useNativeDriver: true }),
      Animated.timing(x, { toValue: 0, duration: 45, useNativeDriver: true }),
    ]);

    const anim = continuous
      ? Animated.loop(Animated.sequence([burst, Animated.delay(1400)]))
      : Animated.loop(burst, { iterations: 5 });

    anim.start();
    return () => {
      anim.stop();
      x.setValue(0);
    };
  }, [active, continuous, x]);

  return { transform: [{ translateX: x }] };
}

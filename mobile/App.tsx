import React, { memo, useCallback, useEffect, useMemo, useState } from "react";
import { StyleSheet } from "react-native";
import { NavigationContainer } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { SafeAreaProvider, useSafeAreaInsets } from "react-native-safe-area-context";
import { MaterialDesignIcons } from "@react-native-vector-icons/material-design-icons";
import { storage } from "./src/lib/storage";
import { CartProvider } from "./src/lib/cart";
import { colors } from "./src/theme";
import { getStaffUser } from "./src/lib/api";
import { useLayoutScale } from "./src/lib/layout";
import { LoginScreen } from "./src/screens/LoginScreen";
import { TablesScreen } from "./src/screens/TablesScreen";
import { MenuScreen } from "./src/screens/MenuScreen";
import { ReviewScreen } from "./src/screens/ReviewScreen";
import { TableDetailScreen } from "./src/screens/TableDetailScreen";
import { OrdersScreen, type StaffDuty } from "./src/screens/OrdersScreen";

const Stack = createNativeStackNavigator();
const Tab = createBottomTabNavigator();

const TAB_ICONS = {
  Tables: { focused: "view-grid", idle: "view-grid-outline" },
  Menu: { focused: "silverware-fork-knife", idle: "silverware-fork-knife" },
  Orders: { focused: "receipt-text", idle: "receipt-text-outline" },
  Serve: { focused: "tray-full", idle: "tray" },
  Kitchen: { focused: "fire", idle: "fire" },
} as const;

const TabIcon = memo(function TabIcon({
  label,
  focused,
  color,
  size = 24,
}: {
  label: keyof typeof TAB_ICONS | string;
  focused: boolean;
  color: string;
  size?: number;
}) {
  const names = TAB_ICONS[label as keyof typeof TAB_ICONS] ?? { focused: "circle" as const, idle: "circle-outline" as const };
  return (
    <MaterialDesignIcons
      name={focused ? names.focused : names.idle}
      size={size}
      color={color}
    />
  );
});

function TablesTab({
  navigation,
  onLogout,
}: {
  navigation: any;
  onLogout: () => void;
}) {
  return <TablesScreen navigation={navigation} onLogout={onLogout} />;
}

function MainTabs({ onLogout, duty }: { onLogout: () => void; duty: StaffDuty }) {
  const insets = useSafeAreaInsets();
  const layout = useLayoutScale();
  const tabBarStyle = useMemo(
    () => [
      styles.tabBar,
      {
        height: layout.tabBarBase + Math.max(insets.bottom, 8),
        paddingBottom: Math.max(insets.bottom, 8),
      },
      duty === "SERVER" && styles.tabBarServer,
      duty === "KITCHEN" && styles.tabBarKitchen,
    ],
    [insets.bottom, duty, layout.tabBarBase],
  );

  const canOrder = duty === "FLOOR" || duty === "KITCHEN";
  const iconSize = layout.tabIcon;

  const tablesOptions = useMemo(
    () => ({
      tabBarIcon: ({ focused, color }: { focused: boolean; color: string }) => (
        <TabIcon label="Tables" focused={focused} color={color} size={iconSize} />
      ),
    }),
    [iconSize],
  );
  const menuOptions = useMemo(
    () => ({
      tabBarIcon: ({ focused, color }: { focused: boolean; color: string }) => (
        <TabIcon label="Menu" focused={focused} color={color} size={iconSize} />
      ),
    }),
    [iconSize],
  );
  const boardOptions = useMemo(() => {
    if (duty === "SERVER") {
      return {
        title: "Serve",
        tabBarLabel: "Serve",
        tabBarIcon: ({ focused, color }: { focused: boolean; color: string }) => (
          <TabIcon label="Serve" focused={focused} color={color} size={iconSize} />
        ),
      };
    }
    if (duty === "KITCHEN") {
      return {
        title: "Kitchen",
        tabBarLabel: "Kitchen",
        tabBarIcon: ({ focused, color }: { focused: boolean; color: string }) => (
          <TabIcon label="Kitchen" focused={focused} color={color} size={iconSize} />
        ),
      };
    }
    return {
      title: "Orders",
      tabBarLabel: "Orders",
      tabBarIcon: ({ focused, color }: { focused: boolean; color: string }) => (
        <TabIcon label="Orders" focused={focused} color={color} size={iconSize} />
      ),
    };
  }, [duty, iconSize]);

  const activeTint =
    duty === "SERVER"
      ? colors.tertiaryContainer
      : duty === "KITCHEN"
        ? colors.onSurfaceVariant
        : colors.primary;

  return (
    <Tab.Navigator
      screenOptions={{
        headerShown: false,
        tabBarHideOnKeyboard: true,
        freezeOnBlur: true,
        lazy: true,
        tabBarStyle: canOrder ? tabBarStyle : { display: "none" as const },
        tabBarActiveTintColor: activeTint,
        tabBarInactiveTintColor: colors.onSurfaceVariant,
        tabBarLabelStyle: styles.tabLabel,
      }}
    >
      {canOrder ? (
        <Tab.Screen name="Tables" options={tablesOptions}>
          {(props) => <TablesTab {...props} onLogout={onLogout} />}
        </Tab.Screen>
      ) : null}
      {canOrder ? (
        <Tab.Screen name="Menu" component={MenuScreen} options={menuOptions} />
      ) : null}
      <Tab.Screen name="Orders" options={boardOptions}>
        {() => <OrdersScreen duty={duty} onLogout={onLogout} />}
      </Tab.Screen>
    </Tab.Navigator>
  );
}

function AuthedApp({ onLogout, duty }: { onLogout: () => void; duty: StaffDuty }) {
  return (
    <CartProvider>
      <NavigationContainer>
        <Stack.Navigator
          screenOptions={{
            headerShown: false,
            contentStyle: styles.stackBg,
          }}
        >
          <Stack.Screen name="Tabs">
            {() => <MainTabs onLogout={onLogout} duty={duty} />}
          </Stack.Screen>
          {duty === "FLOOR" || duty === "KITCHEN" ? (
            <>
              <Stack.Screen name="OrderMenu" component={MenuScreen} />
              <Stack.Screen name="Review" component={ReviewScreen} />
              <Stack.Screen name="TableDetail" component={TableDetailScreen} />
            </>
          ) : null}
        </Stack.Navigator>
      </NavigationContainer>
    </CartProvider>
  );
}

export default function App() {
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(false);
  const [duty, setDuty] = useState<StaffDuty>("FLOOR");

  useEffect(() => {
    (async () => {
      const user = await getStaffUser();
      const token = await storage.getItem("access_token");
      if (token && user) {
        setAuthed(true);
        const d = (user.duty || "FLOOR").toUpperCase();
        setDuty(d === "SERVER" || d === "KITCHEN" ? d : "FLOOR");
      }
      setReady(true);
    })();
  }, []);

  const onLoggedIn = useCallback(async () => {
    const user = await getStaffUser();
    const d = (user?.duty || "FLOOR").toUpperCase();
    setDuty(d === "SERVER" || d === "KITCHEN" ? d : "FLOOR");
    setAuthed(true);
  }, []);

  const onLogout = useCallback(async () => {
    const { clearSession } = await import("./src/lib/api");
    await clearSession();
    setAuthed(false);
    setDuty("FLOOR");
  }, []);

  if (!ready) return null;

  return (
    <SafeAreaProvider>
      {authed ? (
        <AuthedApp onLogout={onLogout} duty={duty} />
      ) : (
        <LoginScreen onLoggedIn={onLoggedIn} />
      )}
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  stackBg: { backgroundColor: colors.bg },
  tabBar: {
    backgroundColor: colors.surfaceLow,
    borderTopColor: colors.outlineVariant,
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingTop: 4,
  },
  tabBarServer: {
    borderTopColor: colors.tertiaryContainer,
  },
  tabBarKitchen: {
    borderTopColor: colors.outline,
  },
  tabLabel: { fontSize: 11, fontWeight: "650" },
});

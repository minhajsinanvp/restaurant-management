import React, { useEffect, useState } from "react";
import { NavigationContainer } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { SafeAreaProvider } from "react-native-safe-area-context";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { CartProvider } from "./src/lib/cart";
import { LoginScreen } from "./src/screens/LoginScreen";
import { TablesScreen } from "./src/screens/TablesScreen";
import { MenuScreen } from "./src/screens/MenuScreen";
import { ReviewScreen } from "./src/screens/ReviewScreen";

const Stack = createNativeStackNavigator();

function App() {
  const [loggedIn, setLoggedIn] = useState<boolean | null>(null);

  useEffect(() => {
    AsyncStorage.getItem("access_token").then((t) => setLoggedIn(!!t));
  }, []);

  if (loggedIn === null) return null;

  if (!loggedIn) {
    return (
      <SafeAreaProvider>
        <LoginScreen onLoggedIn={() => setLoggedIn(true)} />
      </SafeAreaProvider>
    );
  }

  return (
    <SafeAreaProvider>
      <CartProvider>
        <NavigationContainer>
          <Stack.Navigator screenOptions={{ headerShown: false }}>
            <Stack.Screen name="Tables">
              {(props) => <TablesScreen {...props} onLogout={() => setLoggedIn(false)} />}
            </Stack.Screen>
            <Stack.Screen name="Menu" component={MenuScreen} />
            <Stack.Screen name="Review" component={ReviewScreen} />
          </Stack.Navigator>
        </NavigationContainer>
      </CartProvider>
    </SafeAreaProvider>
  );
}

export default App;

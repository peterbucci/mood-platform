import type { NativeStackScreenProps } from "@react-navigation/native-stack";

import type { RootStackParamList } from "../router/AppRouter";
import SettingsScreen from "../screens/SettingsScreen";

type Props = NativeStackScreenProps<RootStackParamList, "Settings">;

export default function SettingsPage({ navigation, route }: Props) {
  function clearPrivateScreens() {
    // Preserve the enrollment form and its confirmation, but drop cached data and draft screens.
    navigation.reset({ index: 0, routes: [{ name: "Settings", key: route.key }] });
  }

  return (
    <SettingsScreen
      onForget={clearPrivateScreens}
      startWithWatch={route.params?.watch === true}
      startWithAccess={route.params?.access === true || route.params?.fromCapture === true}
    />
  );
}

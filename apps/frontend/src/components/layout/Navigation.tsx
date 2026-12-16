import { useNavigation } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type { RootStackParamList } from "../../router/AppRouter";
import { colors, radius, spacing } from "../../theme";
import Icon from "../ui/Icon";

export const tabs = [
  { name: "Diary", label: "Diary", icon: "book" },
  { name: "Dashboard", label: "Trends", icon: "trends" },
  { name: "Health", label: "Health", icon: "health" },
  { name: "Settings", label: "Settings", icon: "settings" }
] as const;

export type TabName = (typeof tabs)[number]["name"];

export default function Navigation({ active }: { active: TabName | undefined }) {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  return (
    <View accessibilityRole="tablist" style={styles.bar}>
      {tabs.map(({ name, label, icon }) => {
        const selected = name === active;
        return (
          <Pressable
            key={name}
            accessibilityRole="tab"
            accessibilityLabel={label}
            accessibilityState={{ selected }}
            onPress={() => navigation.navigate(name, undefined, { pop: true })}
            style={({ pressed }) => [styles.tab, pressed && styles.pressed]}
          >
            <View style={[styles.icon, selected && styles.active]}>
              <Icon
                name={icon}
                size={22}
                color={selected ? colors.primaryStrong : colors.textMuted}
              />
            </View>
            <Text
              numberOfLines={1}
              adjustsFontSizeToFit
              maxFontSizeMultiplier={1.35}
              style={[styles.label, selected && styles.selected]}
            >
              {label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    width: "100%",
    maxWidth: 700,
    alignSelf: "center",
    flexDirection: "row",
    paddingVertical: spacing.xs
  },
  tab: {
    flex: 1,
    minWidth: 0,
    minHeight: 54,
    alignItems: "center",
    justifyContent: "center",
    gap: 3
  },
  pressed: { opacity: 0.65 },
  icon: {
    width: "80%",
    maxWidth: 58,
    height: 31,
    borderRadius: radius.pill,
    alignItems: "center",
    justifyContent: "center"
  },
  active: { backgroundColor: colors.primarySurface },
  label: { color: colors.textMuted, fontWeight: "500", fontSize: 12 },
  selected: { color: colors.primaryStrong, fontWeight: "700" }
});

import { useNavigation } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from "react-native";

import type { RootStackParamList } from "../../router/AppRouter";
import { colors, radius, spacing, typography } from "../../theme";
import Icon from "../ui/Icon";

type Props = { title: string; onBack?: () => void };

export default function Header({ title, onBack }: Props) {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { width, fontScale } = useWindowDimensions();
  const compact = width / fontScale < 315;
  return (
    <View style={styles.header}>
      {onBack && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Back"
          style={styles.back}
          onPress={onBack}
        >
          <Icon name="chevron-left" size={22} />
        </Pressable>
      )}
      <Text
        accessibilityRole="header"
        adjustsFontSizeToFit
        maxFontSizeMultiplier={1.5}
        numberOfLines={onBack ? 2 : 1}
        style={[styles.title, (compact || !!onBack) && styles.smallTitle]}
      >
        {title}
      </Text>
      {!onBack && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Check in"
          onPress={() => navigation.navigate("QuickCapture")}
          style={({ pressed }) => [
            styles.capture,
            compact && styles.smallCapture,
            pressed && styles.pressed
          ]}
        >
          {!compact && <Icon name="plus" color={colors.inverseText} size={19} />}
          <Text maxFontSizeMultiplier={1.5} numberOfLines={1} style={styles.action}>
            Check in
          </Text>
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingTop: spacing.lg,
    paddingBottom: spacing.md
  },
  title: { ...typography.title, color: colors.textPrimary, flex: 1 },
  smallTitle: { fontSize: 23, letterSpacing: -0.4 },
  back: {
    width: 46,
    height: 46,
    alignItems: "center",
    justifyContent: "center",
    marginLeft: -spacing.md
  },
  capture: {
    backgroundColor: colors.primary,
    borderRadius: radius.md,
    minHeight: 46,
    paddingHorizontal: spacing.lg,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.xs
  },
  smallCapture: { paddingHorizontal: spacing.md },
  pressed: { opacity: 0.75 },
  action: { ...typography.button, color: colors.inverseText }
});

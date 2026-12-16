import { StyleSheet, Text, useWindowDimensions, View } from "react-native";

import { colors, spacing, typography } from "../../theme";

type FeatureValueRowProps = {
  label: string;
  value: string;
};

export default function FeatureValueRow({ label, value }: FeatureValueRowProps) {
  const { width, fontScale } = useWindowDimensions();
  const stacked = width < 380 || fontScale > 1.15;
  return (
    <View
      accessible
      accessibilityLabel={`${label}, ${value}`}
      style={[styles.row, stacked && styles.stacked]}
    >
      <Text style={[styles.label, !stacked && styles.column]}>{label}</Text>
      <Text style={[styles.value, !stacked && styles.column]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  label: {
    ...typography.body,
    color: colors.textSecondary
  },
  row: {
    alignItems: "flex-start",
    flexDirection: "row",
    gap: spacing.sm,
    justifyContent: "space-between",
    paddingVertical: spacing.sm
  },
  stacked: { flexDirection: "column", gap: spacing.xxs },
  column: { flex: 1 },
  value: {
    ...typography.bodyStrong,
    color: colors.textPrimary,
    fontVariant: ["tabular-nums"],
    textAlign: "right"
  }
});

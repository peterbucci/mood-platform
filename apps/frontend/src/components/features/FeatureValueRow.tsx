import { StyleSheet, Text, useWindowDimensions, View } from "react-native";

import { colors, spacing, typography } from "../../theme";
import InfoText from "../ui/InfoText";

type FeatureValueRowProps = {
  label: string;
  value: string;
  spokenLabel?: string;
  description?: string | null;
};

export default function FeatureValueRow({
  label,
  value,
  spokenLabel,
  description
}: FeatureValueRowProps) {
  const { width, fontScale } = useWindowDimensions();
  const stacked = width < 380 || fontScale > 1.15;
  return (
    <View
      accessible
      accessibilityLabel={[spokenLabel ?? `${label}, ${value}`, description]
        .filter(Boolean)
        .join(". ")}
      style={styles.container}
    >
      <View style={[styles.row, stacked && styles.stacked]}>
        <Text style={[styles.label, !stacked && styles.column]}>{label}</Text>
        <Text style={[styles.value, !stacked && styles.column, !stacked && styles.end]}>
          {value}
        </Text>
      </View>
      {description && <InfoText tone="helper">{description}</InfoText>}
    </View>
  );
}

const styles = StyleSheet.create({
  label: {
    ...typography.body,
    color: colors.textSecondary
  },
  container: { paddingVertical: spacing.sm, gap: spacing.xxs },
  row: {
    alignItems: "flex-start",
    flexDirection: "row",
    gap: spacing.sm,
    justifyContent: "space-between"
  },
  stacked: { flexDirection: "column", gap: spacing.xxs },
  column: { flex: 1 },
  end: { textAlign: "right" },
  value: {
    ...typography.bodyStrong,
    color: colors.textPrimary,
    fontVariant: ["tabular-nums"]
  }
});

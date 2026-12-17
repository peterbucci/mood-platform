import { useState, type ReactNode } from "react";
import { Platform, Pressable, StyleSheet, Text, useWindowDimensions, View } from "react-native";

import { colors, spacing, typography } from "../../theme";
import Icon from "../ui/Icon";

type Props = {
  title: string;
  children: ReactNode;
  summary?: string;
  spokenSummary?: string;
  note?: string;
  leading?: ReactNode;
};

export default function FeatureSectionCard({
  title,
  children,
  summary,
  spokenSummary,
  note,
  leading
}: Props) {
  const [expanded, setExpanded] = useState(false);
  const { width, fontScale } = useWindowDimensions();
  const stacked = width < 420 || fontScale > 1.15;
  const spoken = expanded ? undefined : (spokenSummary ?? summary);
  // Web buttons need the value in their accessible name. Native announces it separately.
  const web = Platform.OS === "web";
  return (
    <View style={!leading && styles.section}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={web && spoken ? `${title}, ${spoken}` : title}
        accessibilityValue={!web && spoken ? { text: spoken } : undefined}
        aria-expanded={expanded}
        onPress={() => setExpanded(!expanded)}
        style={({ pressed }) => [styles.button, pressed && styles.pressed]}
      >
        {leading}
        <View style={[styles.line, stacked && styles.stacked]}>
          <Text style={[styles.title, leading ? styles.heading : undefined]}>{title}</Text>
          {summary && !expanded ? (
            <View style={[styles.values, !stacked && styles.wideValues]}>
              <Text style={styles.summary}>{summary}</Text>
              {note && <Text style={styles.note}>{note}</Text>}
            </View>
          ) : null}
        </View>
        <Icon
          name={expanded ? "chevron-down" : "chevron-right"}
          color={colors.textMuted}
          size={18}
        />
      </Pressable>
      {expanded ? <View style={styles.content}>{children}</View> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  section: {
    borderTopColor: colors.border,
    borderTopWidth: StyleSheet.hairlineWidth
  },
  button: {
    alignItems: "center",
    flexDirection: "row",
    gap: spacing.sm,
    minHeight: 48,
    paddingVertical: spacing.md
  },
  content: { paddingBottom: spacing.md },
  line: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm
  },
  stacked: { flexDirection: "column", alignItems: "flex-start", gap: spacing.xxs },
  title: { ...typography.bodyStrong, color: colors.textPrimary, flexShrink: 1 },
  heading: { ...typography.cardTitle },
  values: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "baseline",
    columnGap: spacing.sm,
    rowGap: spacing.xxs,
    maxWidth: "100%"
  },
  wideValues: { flexShrink: 1, justifyContent: "flex-end" },
  note: { ...typography.helper, color: colors.textSecondary, flexShrink: 1 },
  summary: {
    ...typography.bodyStrong,
    color: colors.primary,
    fontVariant: ["tabular-nums"],
    flexShrink: 1
  },
  pressed: { opacity: 0.65 }
});

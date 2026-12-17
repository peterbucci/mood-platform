import { useState, type ReactNode } from "react";
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from "react-native";

import { colors, spacing, typography } from "../../theme";
import Icon from "../ui/Icon";

type Props = {
  title: string;
  children: ReactNode;
  summary?: string;
  leading?: ReactNode;
};

export default function FeatureSectionCard({ title, children, summary, leading }: Props) {
  const [expanded, setExpanded] = useState(false);
  const { width, fontScale } = useWindowDimensions();
  const stacked = width < 420 || fontScale > 1.15;
  return (
    <View style={!leading && styles.section}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={title}
        accessibilityValue={summary && !expanded ? { text: summary } : undefined}
        accessibilityState={{ expanded }}
        onPress={() => setExpanded(!expanded)}
        style={({ pressed }) => [styles.button, pressed && styles.pressed]}
      >
        {leading}
        <View style={[styles.line, stacked && styles.stacked]}>
          <Text style={[styles.title, leading ? styles.heading : undefined]}>{title}</Text>
          {summary && !expanded ? <Text style={styles.summary}>{summary}</Text> : null}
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
  summary: {
    ...typography.bodyStrong,
    color: colors.primary,
    fontVariant: ["tabular-nums"],
    flexShrink: 1
  },
  pressed: { opacity: 0.65 }
});

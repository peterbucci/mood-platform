import { useState, type ReactNode } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { colors, spacing, typography } from "../../theme";
import Icon from "../ui/Icon";

type Props = { title: string; children: ReactNode };

export default function FeatureSectionCard({ title, children }: Props) {
  const [expanded, setExpanded] = useState(false);
  return (
    <View style={styles.section}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded }}
        onPress={() => setExpanded(!expanded)}
        style={({ pressed }) => [styles.button, pressed && styles.pressed]}
      >
        <Text style={styles.title}>{title}</Text>
        <Icon name={expanded ? "chevron-down" : "chevron-right"} size={18} />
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
    paddingVertical: spacing.sm
  },
  content: { paddingBottom: spacing.md },
  title: { ...typography.bodyStrong, color: colors.textPrimary, flex: 1 },
  pressed: { opacity: 0.65 }
});

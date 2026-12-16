import { type ComponentProps, type ReactNode, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { colors, spacing, typography } from "../../theme";
import Icon, { IconBadge } from "../ui/Icon";

type Props = ComponentProps<typeof IconBadge> & {
  title: string;
  summary: string;
  children: ReactNode;
  initiallyOpen?: boolean;
  onCollapse?: () => void;
  warning?: boolean;
  disabled?: boolean;
};

export default function SettingsSection({
  name,
  tone,
  title,
  summary,
  children,
  initiallyOpen = false,
  onCollapse,
  warning,
  disabled = false
}: Props) {
  const [expanded, setExpanded] = useState(initiallyOpen);
  return (
    <View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${title}, ${summary}`}
        accessibilityState={{ expanded, disabled }}
        disabled={disabled}
        style={({ pressed }) => [styles.header, pressed && styles.pressed]}
        onPress={() => {
          if (expanded) onCollapse?.();
          setExpanded(!expanded);
        }}
      >
        <IconBadge name={name} tone={tone} />
        <View style={styles.label}>
          <Text style={styles.title}>{title}</Text>
          <Text
            accessibilityLiveRegion="polite"
            style={[styles.summary, warning && styles.warning]}
          >
            {summary}
          </Text>
        </View>
        {!disabled && (
          <View style={expanded && styles.open}>
            <Icon name="chevron-down" size={18} color={colors.textMuted} />
          </View>
        )}
      </Pressable>
      {expanded && <View style={styles.details}>{children}</View>}
    </View>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingVertical: spacing.lg,
    minHeight: 48
  },
  pressed: { opacity: 0.65 },
  label: { flex: 1, gap: spacing.xxs },
  title: { ...typography.cardTitle, color: colors.textPrimary },
  summary: { ...typography.helper, color: colors.textSecondary },
  warning: { color: colors.warningText },
  open: { transform: [{ rotate: "180deg" }] },
  details: { gap: spacing.md, paddingBottom: spacing.lg }
});

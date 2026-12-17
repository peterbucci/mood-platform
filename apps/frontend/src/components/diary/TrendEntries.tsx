import { Pressable, StyleSheet, Text, useWindowDimensions, View } from "react-native";

import type { SummaryEntry } from "../../api/diarySummary";
import { colors, radius, spacing, typography } from "../../theme";
import type { Dimension } from "../../types/diary";
import { describeRating, usesCurrentQuestions } from "../../utils/dashboardAnalytics";
import { checkInTime, checkInType } from "../../utils/diaryFormatting";
import AppButton from "../ui/AppButton";
import Icon, { IconBadge } from "../ui/Icon";

type Props = {
  rows: SummaryEntry[];
  metric: Dimension;
  title: string;
  visible: number;
  setVisible: (count: number) => void;
  onOpen: (id: string) => void;
};

const pageSize = 20;

export default function TrendEntries({ rows, metric, title, visible, setVisible, onOpen }: Props) {
  const { width, fontScale } = useWindowDimensions();
  const compact = width / fontScale < 280;
  const count = `${rows.length} synced ${rows.length === 1 ? "check-in" : "check-ins"}`;
  return (
    <>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: visible > 0 }}
        accessibilityLabel={`View check-ins, ${count}`}
        onPress={() => setVisible(visible ? 0 : pageSize)}
        style={({ pressed }) => [styles.row, pressed && styles.pressed]}
      >
        <IconBadge name="book" />
        <View style={styles.heading}>
          <Text style={styles.title}>View check-ins</Text>
          <Text style={styles.caption}>{count}</Text>
        </View>
        <View style={visible > 0 && styles.open}>
          <Icon name="chevron-down" color={colors.textMuted} />
        </View>
      </Pressable>
      {visible > 0 &&
        rows
          .slice(-visible)
          .reverse()
          .map((entry) => {
            const current = usesCurrentQuestions(entry);
            const value = entry[metric];
            const source = checkInType(entry);
            const instant = new Date(entry.observed_at);
            const date = instant.toLocaleDateString(undefined, { month: "short", day: "numeric" });
            const time = `${date} · ${checkInTime(entry.observed_at)}`;
            const label = current
              ? `${title}, ${describeRating(entry, metric)}`
              : `${time}, Older questions`;
            return (
              <Pressable
                key={entry.id}
                accessibilityRole="button"
                accessibilityLabel={`${source}, ${label}`}
                accessibilityHint="Open diary entry"
                onPress={() => onOpen(entry.id)}
                style={({ pressed }) => [styles.row, pressed && styles.pressed]}
              >
                <View style={[styles.details, compact && styles.stack]}>
                  <View style={compact ? styles.stackedHeading : styles.heading}>
                    <Text style={styles.time}>{time}</Text>
                    <Text style={styles.caption}>{source}</Text>
                  </View>
                  {current && value !== null ? (
                    <Text style={styles.score}>{value} / 7</Text>
                  ) : (
                    <Text style={styles.caption}>{current ? "Skipped" : "Older questions"}</Text>
                  )}
                </View>
                <Icon name="chevron-right" size={18} color={colors.textMuted} />
              </Pressable>
            );
          })}
      {visible > 0 && visible < rows.length && (
        <AppButton
          label="Show more check-ins"
          variant="outline"
          onPress={() => setVisible(visible + pageSize)}
          style={styles.more}
        />
      )}
    </>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingVertical: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border
  },
  pressed: { opacity: 0.7 },
  heading: { flex: 1, minWidth: 0, gap: 2 },
  stackedHeading: { gap: 2 },
  title: { ...typography.cardTitle, color: colors.textPrimary },
  caption: { ...typography.helper, color: colors.textMuted, flexShrink: 1 },
  open: { transform: [{ rotate: "180deg" }] },
  details: { flex: 1, minWidth: 0, flexDirection: "row", alignItems: "center", gap: spacing.xs },
  stack: { flexDirection: "column", alignItems: "flex-start" },
  time: { ...typography.bodyStrong, color: colors.textPrimary },
  score: {
    ...typography.bodyStrong,
    color: colors.primaryStrong,
    backgroundColor: colors.primarySurface,
    paddingVertical: spacing.xxs,
    paddingHorizontal: spacing.sm,
    borderRadius: radius.sm,
    fontVariant: ["tabular-nums"]
  },
  more: { marginBottom: spacing.md }
});

import { useRef, useState, type ComponentRef } from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";

import type { SummaryEntry } from "../../api/diarySummary";
import { colors, radius, spacing, typography } from "../../theme";
import type { Dimension } from "../../types/diary";
import { checkInTime, diaryDays } from "../../utils/diaryFormatting";
import InfoText from "../ui/InfoText";

export function describe(entry: SummaryEntry, key: Dimension) {
  const date = new Date(entry.observed_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric"
  });
  const value = entry[key];
  return `${date}, ${checkInTime(entry.observed_at)} · ${value === null ? "Skipped" : value + " of 7"}`;
}

const position = (level: number) => ({ bottom: `${((level - 1) / 6) * 100}%` as const });

export default function RatingPlot({
  entries,
  metric,
  title
}: {
  entries: SummaryEntry[];
  metric: Dimension;
  title: string;
}) {
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const [viewport, setViewport] = useState(0);
  const [width, setWidth] = useState(0);
  const label =
    entries.length <= 12
      ? entries.map((entry) => describe(entry, metric)).join(". ")
      : `${entries.length} check-ins. Open View check-ins for individual times and ratings.`;

  return (
    <>
      <View accessible accessibilityRole="image" accessibilityLabel={`${title}, 1 to 7. ${label}`}>
        {/* Only the observations and dates move. Keep the scale and guides in view. */}
        <View style={[styles.plot, styles.axis]}>
          {[7, 6, 5, 4, 3, 2, 1].map((level) => (
            <View key={level} style={[styles.line, position(level)]}>
              <Text maxFontSizeMultiplier={1.5} style={styles.tick}>
                {level}
              </Text>
              {level % 2 === 1 && <View style={styles.guide} />}
            </View>
          ))}
        </View>
        <ScrollView
          ref={scroll}
          horizontal
          style={styles.scroll}
          contentContainerStyle={styles.content}
          onLayout={({ nativeEvent }) => setViewport(nativeEvent.layout.width)}
          onContentSizeChange={(size) => {
            setWidth(size);
            scroll.current?.scrollToEnd({ animated: false });
          }}
        >
          {diaryDays(entries).map(({ key, date, items }) => (
            <View
              key={key}
              style={{ flexGrow: items.length, minWidth: Math.max(60, items.length * 24) }}
            >
              <View style={styles.plot}>
                {items.map((entry) => {
                  const value = entry[metric];
                  return (
                    <View key={entry.id} style={styles.column}>
                      {value === null ? (
                        <Text style={styles.skipped} maxFontSizeMultiplier={1.3}>
                          —
                        </Text>
                      ) : (
                        <View style={[styles.dot, position(value)]} />
                      )}
                    </View>
                  );
                })}
              </View>
              <View>
                {items.length > 1 && <View style={styles.daySpan} />}
                <Text style={styles.date} maxFontSizeMultiplier={1.3}>
                  {date}
                </Text>
              </View>
            </View>
          ))}
        </ScrollView>
      </View>
      {viewport > 0 && width > viewport + 1 && (
        <InfoText tone="helper">Scroll sideways to see more check-ins.</InfoText>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  scroll: { marginLeft: spacing.xxl },
  content: { flexGrow: 1, paddingBottom: spacing.sm },
  plot: {
    height: 162,
    marginTop: spacing.xl,
    marginBottom: spacing.xxl,
    flexDirection: "row"
  },
  axis: { position: "absolute", left: 0, right: 0 },
  line: {
    position: "absolute",
    left: 0,
    right: 0,
    flexDirection: "row",
    height: 32,
    marginBottom: -16,
    alignItems: "center"
  },
  tick: { ...typography.helper, lineHeight: 16, width: spacing.xxl, color: colors.textMuted },
  guide: { backgroundColor: colors.border, height: 1, flex: 1 },
  column: { flex: 1, alignItems: "center" },
  dot: {
    position: "absolute",
    width: 13,
    height: 13,
    marginBottom: -6.5,
    borderRadius: radius.pill,
    backgroundColor: colors.primary
  },
  skipped: {
    position: "absolute",
    bottom: -18,
    ...typography.helper,
    lineHeight: 14,
    color: colors.textMuted
  },
  daySpan: {
    position: "absolute",
    top: -spacing.xs,
    left: spacing.xs,
    right: spacing.xs,
    height: 2,
    backgroundColor: colors.borderStrong
  },
  date: { ...typography.helper, textAlign: "center", color: colors.textSecondary }
});

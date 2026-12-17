import { memo, useEffect, useMemo, useRef, useState, type ComponentRef } from "react";
import { Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from "react-native";

import type { SummaryEntry } from "../../api/diarySummary";
import { colors, radius, spacing, typography } from "../../theme";
import type { Dimension } from "../../types/diary";
import { describeRating } from "../../utils/dashboardAnalytics";
import { diaryDays } from "../../utils/diaryFormatting";
import InfoText from "../ui/InfoText";

const touchWidth = 44;
const position = (level: number) => ({ bottom: `${((level - 1) / 6) * 100}%` as const });

type Props = {
  entries: SummaryEntry[];
  metric: Dimension;
  title: string;
  focusedId: string;
  onSelect: (id: string) => void;
};

function RatingPlot({ entries, metric, title, focusedId, onSelect }: Props) {
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const offset = useRef(0);
  const [viewport, setViewport] = useState(0);
  const [width, setWidth] = useState(0);
  const { fontScale } = useWindowDimensions();
  const groups = useMemo(() => {
    const dateWidth = Math.ceil(62 * Math.min(fontScale, 1.3));
    return diaryDays(entries).map(({ key, date, items }) => ({
      key,
      date,
      minWidth: Math.max(dateWidth, items.length * touchWidth),
      items: items.map((entry) => ({
        id: entry.id,
        value: entry[metric],
        label: describeRating(entry, metric)
      }))
    }));
  }, [entries, fontScale, metric]);

  // In a scrolling plot the days have their minimum widths. Reveal the selected
  // answer after a refresh or rating change, without moving a visible point on tap.
  useEffect(() => {
    if (!viewport || width <= viewport + 1) return;
    let left = 0;
    for (const group of groups) {
      const index = group.items.findIndex((item) => item.id === focusedId);
      if (index >= 0) {
        const x = left + ((index + 0.5) * group.minWidth) / group.items.length;
        if (x < offset.current + 16 || x > offset.current + viewport - 16) {
          const target = Math.max(0, Math.min(width - viewport, x - viewport / 2));
          scroll.current?.scrollTo({ x: target, animated: false });
        }
        return;
      }
      left += group.minWidth;
    }
  }, [focusedId, groups, width, viewport]);

  return (
    <View style={styles.chart}>
      {/* Keep the axis fixed. Each check-in has its own full-height touch target. */}
      <View
        accessible
        accessibilityRole="image"
        accessibilityLabel={`${title}, 1 to 7. ${entries.length} ${entries.length === 1 ? "check-in" : "check-ins"}, earliest first.`}
        style={[styles.plot, styles.axis]}
      >
        {[7, 6, 5, 4, 3, 2, 1].map((level) => (
          <View key={level} style={[styles.line, position(level)]}>
            <Text maxFontSizeMultiplier={1.5} style={styles.tick}>
              {level}
            </Text>
            <View style={[styles.guide, level === 4 && styles.midpoint]} />
          </View>
        ))}
      </View>
      <ScrollView
        ref={scroll}
        horizontal
        style={styles.scroll}
        contentContainerStyle={styles.content}
        onLayout={({ nativeEvent }) => setViewport(nativeEvent.layout.width)}
        onContentSizeChange={setWidth}
        scrollEventThrottle={32}
        onScroll={({ nativeEvent }) => {
          offset.current = nativeEvent.contentOffset.x;
        }}
      >
        {groups.map(({ key, date, items, minWidth }) => (
          <View key={key} style={{ flexGrow: items.length, width: minWidth, flexShrink: 0 }}>
            <View style={styles.plot}>
              {items.map(({ id, value, label }) => {
                const focused = id === focusedId;
                return (
                  <Pressable
                    key={id}
                    accessibilityRole="button"
                    accessibilityLabel={`${title}, ${label}`}
                    accessibilityState={{ selected: focused }}
                    accessibilityHint="Show this check-in above the chart"
                    onPress={() => onSelect(id)}
                    style={({ pressed }) => [styles.column, pressed && styles.pressed]}
                  >
                    <View pointerEvents="none" style={styles.track}>
                      {focused && <View style={styles.band} />}
                      {value === null ? (
                        <Text style={styles.skipped} maxFontSizeMultiplier={1.3}>
                          —
                        </Text>
                      ) : (
                        <View style={[styles.dot, position(value), focused && styles.focused]}>
                          {focused && <View style={styles.center} />}
                        </View>
                      )}
                    </View>
                  </Pressable>
                );
              })}
            </View>
            <Text
              accessible={false}
              style={[
                styles.date,
                items.some((item) => item.id === focusedId) && styles.activeDate
              ]}
              maxFontSizeMultiplier={1.3}
            >
              {date}
            </Text>
          </View>
        ))}
      </ScrollView>
      {viewport > 0 && width > viewport + 1 && (
        <InfoText tone="helper">Swipe sideways for more check-ins.</InfoText>
      )}
    </View>
  );
}

export default memo(RatingPlot);

const styles = StyleSheet.create({
  chart: { gap: spacing.xs },
  scroll: { marginLeft: spacing.xxl },
  content: { flexGrow: 1, paddingBottom: spacing.xs },
  plot: { height: 196, flexDirection: "row" },
  axis: { position: "absolute", left: 0, right: 0, top: 16, height: 156 },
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
  guide: { backgroundColor: colors.border, height: StyleSheet.hairlineWidth, flex: 1 },
  midpoint: { backgroundColor: colors.borderStrong },
  column: { flex: 1, minWidth: touchWidth, alignItems: "center" },
  pressed: { opacity: 0.6 },
  track: { width: 32, position: "absolute", top: 16, bottom: 24, alignItems: "center" },
  band: {
    position: "absolute",
    top: -14,
    bottom: -18,
    width: 30,
    borderRadius: radius.pill,
    backgroundColor: colors.primarySurface,
    opacity: 0.75
  },
  dot: {
    position: "absolute",
    width: 12,
    height: 12,
    marginBottom: -6,
    borderRadius: radius.pill,
    backgroundColor: colors.primary
  },
  focused: {
    width: 20,
    height: 20,
    marginBottom: -10,
    backgroundColor: colors.surface,
    borderWidth: 2,
    borderColor: colors.primary,
    justifyContent: "center",
    alignItems: "center"
  },
  center: { width: 10, height: 10, borderRadius: radius.pill, backgroundColor: colors.primary },
  skipped: {
    position: "absolute",
    bottom: -21,
    ...typography.cardTitle,
    lineHeight: 16,
    color: colors.textSecondary
  },
  date: { ...typography.helper, textAlign: "center", color: colors.textMuted },
  activeDate: { color: colors.primaryStrong, fontWeight: "600" }
});

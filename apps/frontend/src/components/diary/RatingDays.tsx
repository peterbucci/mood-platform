import { StyleSheet, Text, View } from "react-native";

import { colors, spacing, typography } from "../../theme";
import { dateSpan, type CoverageDay } from "../../utils/dashboardAnalytics";

const labels = { rated: "Rated", skipped: "Skipped only", empty: "No check-in" } as const;

function describeDays(days: CoverageDay[]) {
  const spans: string[] = [];
  for (let start = 0; start < days.length; ) {
    let end = start;
    while (days[end + 1]?.status === days[start].status) end++;
    spans.push(`${dateSpan(days[start].date, days[end].date)}, ${labels[days[start].status]}`);
    start = end + 1;
  }
  return spans.join(". ");
}

// One full-width calendar stays visible even when the observation plot scrolls.
// A day with a mix of answers and skips counts as rated. The plot retains both.
export default function RatingDays({ days, title }: { days: CoverageDay[]; title: string }) {
  return (
    <View
      accessible
      accessibilityLabel={`${title} by day. ${describeDays(days)}`}
      style={styles.calendar}
    >
      <View style={styles.strip}>
        {days.map(({ date, status }) => (
          <View key={date} style={[styles.cell, styles[status]]} />
        ))}
      </View>
      <View style={styles.legend}>
        {(["rated", "skipped", "empty"] as const).map((status) =>
          days.some((day) => day.status === status) ? (
            <View key={status} style={styles.key}>
              <View style={[styles.swatch, styles[status]]} />
              <Text style={styles.caption}>{labels[status]}</Text>
            </View>
          ) : null
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  calendar: { gap: spacing.xs },
  strip: { flexDirection: "row", alignItems: "center", gap: 3 },
  cell: { flex: 1, borderRadius: 3 },
  rated: { height: 14, backgroundColor: colors.primary },
  skipped: { height: 14, borderWidth: 1.5, borderColor: colors.textMuted },
  empty: { height: 4, backgroundColor: colors.borderStrong },
  legend: { flexDirection: "row", flexWrap: "wrap", columnGap: spacing.md, rowGap: spacing.xxs },
  key: { flexDirection: "row", alignItems: "center", gap: spacing.xxs },
  swatch: { width: 10, borderRadius: 2 },
  caption: { ...typography.helper, color: colors.textSecondary, flexShrink: 1 }
});

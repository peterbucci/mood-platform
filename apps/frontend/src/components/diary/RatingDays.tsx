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

type Props = {
  days: CoverageDay[];
  title: string;
  period: string;
  activeDays: number;
};

// Each date has one marker, regardless of how many observations are on the plot.
export default function RatingDays({ days, title, period, activeDays }: Props) {
  const counts = { rated: 0, skipped: 0, empty: 0 };
  for (const day of days) counts[day.status]++;
  const heading = activeDays ? `${title} by day` : "Check-in days";
  return (
    <View style={styles.calendar}>
      <View style={styles.summary} accessibilityLiveRegion="polite">
        <Text accessibilityRole="header" style={styles.title}>
          {heading}
        </Text>
        <Text style={styles.period}>{period}</Text>
      </View>
      <Text style={styles.caption}>
        Check-ins on {activeDays} of {days.length} days
      </Text>
      <View
        accessible
        accessibilityLabel={`${heading}. ${describeDays(days)}`}
        style={styles.keyArea}
      >
        <View style={[styles.strip, days.length === 7 && styles.week]}>
          {days.map(({ date, status }) => (
            <View key={date} style={[styles.cell, styles[status]]} />
          ))}
        </View>
        <View style={styles.legend}>
          {(["rated", "skipped", "empty"] as const).map((status) =>
            counts[status] ? (
              <View key={status} style={styles.key}>
                <View style={[styles.swatch, styles[status]]} />
                <Text style={styles.caption}>
                  {labels[status]} <Text style={styles.count}>{counts[status]}</Text>
                </Text>
              </View>
            ) : null
          )}
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  calendar: { gap: 2, paddingTop: spacing.lg, paddingBottom: spacing.md },
  summary: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "baseline",
    justifyContent: "space-between",
    columnGap: spacing.sm
  },
  title: { ...typography.cardTitle, color: colors.textPrimary, flexShrink: 1 },
  period: { ...typography.helper, color: colors.textSecondary, fontWeight: "600" },
  keyArea: { marginTop: spacing.md, gap: spacing.sm },
  strip: { flexDirection: "row", alignItems: "center", gap: 3 },
  week: { gap: spacing.xs },
  cell: { flex: 1, borderRadius: 3 },
  rated: { height: 16, backgroundColor: colors.primary },
  skipped: { height: 16, borderWidth: 1.5, borderColor: colors.textMuted },
  empty: { height: 5, backgroundColor: colors.borderStrong },
  legend: { flexDirection: "row", flexWrap: "wrap", columnGap: spacing.md, rowGap: spacing.xxs },
  key: { flexDirection: "row", alignItems: "center", gap: spacing.xxs },
  swatch: { width: 9, maxHeight: 11, borderRadius: 2 },
  count: { fontWeight: "700", color: colors.textPrimary },
  caption: { ...typography.helper, color: colors.textSecondary, flexShrink: 1 }
});

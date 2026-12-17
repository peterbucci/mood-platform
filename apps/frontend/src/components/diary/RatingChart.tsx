import { useState } from "react";
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from "react-native";

import type { SummaryEntry } from "../../api/diarySummary";
import { colors, radius, spacing, typography } from "../../theme";
import type { Dimension } from "../../types/diary";
import { describeRating, type diaryCoverage } from "../../utils/dashboardAnalytics";
import { checkInTime } from "../../utils/diaryFormatting";
import AppCard from "../ui/AppCard";
import Icon from "../ui/Icon";
import InfoText from "../ui/InfoText";
import RatingPlot from "./RatingPlot";

type Questions = ReturnType<typeof diaryCoverage>["questions"];
type Props = {
  entries: SummaryEntry[];
  questions: Questions;
  selected: number;
  onChoose: (index: number) => void;
  focusedId: string | undefined;
  onFocus: (id: string) => void;
  onOpen: (id: string) => void;
};

function ratingCount(count: number) {
  return `${count} ${count === 1 ? "rating" : "ratings"}`;
}

function Reading({
  entry,
  metric,
  anchors,
  latest,
  onOpen
}: {
  entry: SummaryEntry;
  metric: Dimension;
  anchors: readonly string[];
  latest: boolean;
  onOpen: Props["onOpen"];
}) {
  const value = entry[metric];
  const description = value === null ? "Skipped" : anchors[value - 1];
  const date = new Date(entry.observed_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric"
  });
  const prefix = latest ? "Latest rating" : "Selected";
  const { width, fontScale } = useWindowDimensions();
  const stacked = width / fontScale < 275;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${prefix}, ${describeRating(entry, metric)}${value === null ? "" : ", " + description}`}
      accessibilityLiveRegion="polite"
      accessibilityHint="Open this diary entry"
      onPress={() => onOpen(entry.id)}
      style={({ pressed }) => [styles.reading, pressed && styles.pressed]}
    >
      <View style={[styles.summary, stacked && styles.stacked]}>
        <Text style={styles.number}>
          {value ?? "—"}
          <Text style={styles.scale}>{value !== null && " / 7"}</Text>
        </Text>
        <View style={styles.description}>
          <Text style={styles.title}>{description}</Text>
          <Text style={styles.date}>
            {prefix} · {date}, {checkInTime(entry.observed_at)}
          </Text>
        </View>
      </View>
      <Icon name="chevron-right" color={colors.textMuted} size={18} />
    </Pressable>
  );
}

export default function RatingChart({
  entries,
  questions,
  selected,
  onChoose,
  focusedId,
  onFocus,
  onOpen
}: Props) {
  const [showHelp, setShowHelp] = useState(false);
  const { width, fontScale } = useWindowDimensions();
  const compact = width / fontScale < 340;
  const question = questions[selected];
  const { key, title, count, anchors } = question;
  // The newest entry can be a skip. Show the actual date of the last answer.
  const latest = question.latest;
  const focused = latest && (entries.find((entry) => entry.id === focusedId) ?? latest);
  const skipped = entries.length - count;

  return (
    <AppCard style={styles.card}>
      <View
        accessibilityRole="radiogroup"
        accessibilityLabel="Rating to show"
        style={[styles.choices, compact && styles.wrap]}
      >
        {questions.map((item, index) => {
          const checked = index === selected;
          return (
            <Pressable
              key={item.key}
              accessibilityRole="radio"
              accessibilityLabel={`${item.title}, ${ratingCount(item.count)}`}
              accessibilityState={{ checked }}
              onPress={() => onChoose(index)}
              style={({ pressed }) => [
                styles.choice,
                compact && styles.compact,
                checked && styles.active,
                pressed && styles.pressed
              ]}
            >
              <Text style={[styles.choiceLabel, checked && styles.activeLabel]}>
                {item.key === "activation" ? "Activation" : item.title}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {focused ? (
        <>
          <Reading
            entry={focused}
            metric={key}
            anchors={anchors}
            latest={focused.id === latest?.id}
            onOpen={onOpen}
          />
          <RatingPlot
            entries={entries}
            metric={key}
            title={title}
            focusedId={focused.id}
            onSelect={onFocus}
          />
        </>
      ) : (
        <View style={styles.empty}>
          <Text style={styles.title}>No {title.toLowerCase()} ratings</Text>
          <InfoText tone="helper">
            You skipped this question at every check-in in this period. Choose another rating above.
          </InfoText>
        </View>
      )}
      <View style={styles.bottom}>
        <View style={styles.notes}>
          <Text style={styles.total}>
            {ratingCount(count)}
            {skipped > 0 ? ` · ${skipped} skipped` : ""}
          </Text>
          {focused && entries.length > 1 && (
            <InfoText tone="helper">
              Tap a dot{skipped ? " or dash" : ""} to see the check-in.
            </InfoText>
          )}
        </View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="About this rating"
          accessibilityState={{ expanded: showHelp }}
          onPress={() => setShowHelp(!showHelp)}
          style={[styles.helpButton, showHelp && styles.open]}
        >
          <Icon name="help" size={22} />
        </Pressable>
      </View>
      {showHelp && (
        <View style={styles.help}>
          <Text style={styles.total}>{question.question}</Text>
          <InfoText>{question.hint}</InfoText>
          {[1, 4, 7].map((level) => (
            <Text style={styles.anchor} key={level}>
              {level} · {anchors[level - 1]}
            </Text>
          ))}
          <InfoText tone="helper">
            Dates follow your device's time zone. Each dot is one answer, earliest first. A dash
            means you skipped this question. The timeline below covers every day, including days
            without a check-in.
          </InfoText>
          <InfoText tone="helper">
            These counts describe your diary. Study eligibility is assessed separately.
          </InfoText>
        </View>
      )}
    </AppCard>
  );
}

const styles = StyleSheet.create({
  card: { paddingTop: spacing.xxs, paddingBottom: spacing.sm },
  choices: {
    flexDirection: "row",
    justifyContent: "space-between",
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border
  },
  wrap: { flexWrap: "wrap" },
  choice: {
    minHeight: 46,
    minWidth: 44,
    justifyContent: "center",
    alignItems: "center",
    borderBottomWidth: 3,
    borderBottomColor: "transparent",
    paddingTop: 3
  },
  compact: { width: "50%", paddingVertical: spacing.sm },
  choiceLabel: {
    ...typography.bodyStrong,
    fontSize: 14,
    color: colors.textMuted,
    textAlign: "center"
  },
  active: { borderBottomColor: colors.primary },
  activeLabel: { color: colors.primaryStrong, fontWeight: "700" },
  pressed: { opacity: 0.65 },
  reading: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.xxs,
    minHeight: 68,
    paddingVertical: spacing.sm
  },
  summary: { flexDirection: "row", alignItems: "center", flex: 1, minWidth: 0, gap: spacing.md },
  stacked: { flexDirection: "column", alignItems: "flex-start", gap: spacing.xs },
  number: {
    fontSize: 38,
    letterSpacing: -1.1,
    fontWeight: "700",
    color: colors.primary,
    fontVariant: ["tabular-nums"]
  },
  scale: { fontSize: 16, fontWeight: "500", color: colors.textMuted, letterSpacing: 0 },
  description: { flexShrink: 1, gap: 2 },
  title: { ...typography.sectionTitle, color: colors.textPrimary },
  date: { ...typography.helper, color: colors.textMuted },
  bottom: {
    flexDirection: "row",
    gap: spacing.sm,
    alignItems: "center",
    borderTopWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    paddingTop: spacing.sm
  },
  notes: { flex: 1 },
  total: { ...typography.bodyStrong, color: colors.textPrimary },
  helpButton: {
    width: 44,
    height: 44,
    borderRadius: radius.pill,
    alignItems: "center",
    justifyContent: "center"
  },
  open: { backgroundColor: colors.primarySurface },
  help: { gap: spacing.sm, paddingBottom: spacing.sm },
  anchor: { ...typography.body, color: colors.primaryStrong },
  empty: { paddingVertical: spacing.xl, gap: spacing.xs }
});

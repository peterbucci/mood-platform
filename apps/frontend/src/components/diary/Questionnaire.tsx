import { useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, useWindowDimensions, View } from "react-native";

import { colors, radius, spacing, typography } from "../../theme";
import type { Answers, Rating } from "../../types/diary";
import type { QuestionnaireDefinition } from "../../utils/questionnaire";
import AppCard from "../ui/AppCard";
import Icon, { IconBadge } from "../ui/Icon";

type Props = {
  definition: QuestionnaireDefinition;
  answers: Answers;
  disabled: boolean;
  onChange: (patch: Partial<Answers>) => void;
};

function RatingQuestion({
  item,
  answer,
  disabled,
  onChange,
  stacked
}: {
  item: QuestionnaireDefinition["questions"][number];
  answer: Rating | null;
  disabled: boolean;
  onChange: Props["onChange"];
  stacked: boolean;
}) {
  const { title, question, hint, anchors, key } = item;
  const [explaining, setExplaining] = useState(false);
  return (
    <View style={styles.question}>
      <View style={styles.row}>
        <Text accessibilityRole="header" style={[styles.heading, styles.fill]}>
          {question}
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Explain ${title}`}
          accessibilityState={{ expanded: explaining }}
          focusable
          onPress={() => setExplaining(!explaining)}
          style={[styles.help, explaining && styles.helpOpen]}
        >
          <Icon name="help" size={21} color={colors.primary} />
        </Pressable>
      </View>
      {explaining && <Text style={styles.hint}>{hint}</Text>}
      <View style={stacked ? styles.list : styles.scale}>
        {anchors.map((anchor, i) => {
          const value = (i + 1) as Rating;
          const checked = answer === value;
          return (
            <Pressable
              key={value}
              accessibilityRole="radio"
              accessibilityLabel={`${title}, ${value} of 7, ${anchor}`}
              accessibilityState={{ checked, disabled }}
              accessibilityHint={checked ? "Activate again to clear" : undefined}
              disabled={disabled}
              focusable
              onPress={() => onChange({ [key]: checked ? null : value })}
              style={!stacked && styles.fill}
            >
              <View
                style={[styles.number, stacked && styles.listOption, checked && styles.selected]}
              >
                <Text style={[styles.digit, checked && styles.inverse]}>{value}</Text>
                {stacked && (
                  <Text style={[styles.label, styles.fill, checked && styles.inverse]}>
                    {anchor}
                  </Text>
                )}
              </View>
            </Pressable>
          );
        })}
      </View>
      {!stacked && (
        <>
          {/* The original instrument keeps the endpoints and midpoint visible. */}
          <View style={styles.row}>
            <Text style={[styles.anchor, answer === 1 && styles.picked]}>{anchors[0]}</Text>
            <Text style={[styles.anchor, styles.center, answer === 4 && styles.picked]}>
              {anchors[3]}
            </Text>
            <Text style={[styles.anchor, styles.right, answer === 7 && styles.picked]}>
              {anchors[6]}
            </Text>
          </View>
          {answer !== null && answer !== 1 && answer !== 4 && answer !== 7 && (
            <Text style={[styles.center, styles.picked]}>{anchors[answer - 1]}</Text>
          )}
        </>
      )}
    </View>
  );
}

function Choices({
  title,
  options,
  selected,
  onSelect,
  disabled,
  multiple = false
}: {
  title: string;
  options: readonly string[];
  selected: (option: string) => boolean;
  onSelect: (option: string) => void;
  disabled: boolean;
  multiple?: boolean;
}) {
  return (
    <View style={styles.section}>
      <Text style={styles.heading}>{title}</Text>
      <View style={styles.chips}>
        {options.map((option) => {
          const checked = selected(option);
          return (
            <Pressable
              key={option}
              accessibilityRole={multiple ? "checkbox" : "radio"}
              accessibilityState={{ checked, disabled }}
              accessibilityLabel={`${title}, ${option}`}
              disabled={disabled}
              focusable
              onPress={() => onSelect(option)}
              style={[styles.chip, checked && styles.selected]}
            >
              <Text style={[styles.label, checked && styles.inverse]}>
                {checked && "✓ "}
                {option[0].toUpperCase() + option.slice(1)}
              </Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

export default function Questionnaire({ definition, answers, disabled, onChange }: Props) {
  const { contexts, emotions, questions } = definition;
  const [expanded, setExpanded] = useState(false);
  const { width, fontScale } = useWindowDimensions();
  const stacked = width < 320 || width / fontScale < 230;

  return (
    <>
      {questions.map((item) => (
        <RatingQuestion
          key={item.key}
          item={item}
          answer={answers[item.key]}
          disabled={disabled}
          stacked={stacked}
          onChange={onChange}
        />
      ))}
      <AppCard>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Optional details"
          accessibilityHint="Emotions, context and notes"
          accessibilityState={{ expanded }}
          focusable
          onPress={() => setExpanded(!expanded)}
          style={styles.row}
        >
          <IconBadge name="notebook" />
          <View style={styles.fill}>
            <Text style={styles.heading}>Emotions, context and notes</Text>
            <Text style={styles.secondary}>Optional</Text>
          </View>
          <View style={expanded && styles.rotate}>
            <Icon name="chevron-down" color={colors.textMuted} />
          </View>
        </Pressable>
        {expanded && (
          <>
            <Choices
              title="Emotions"
              options={emotions}
              multiple
              disabled={disabled}
              selected={(word) => answers.emotions.includes(word)}
              onSelect={(word) =>
                onChange({
                  emotions: answers.emotions.includes(word)
                    ? answers.emotions.filter((item) => item !== word)
                    : [...answers.emotions, word]
                })
              }
            />
            {contexts.map(({ key, title, options }) => (
              <Choices
                key={key}
                title={title}
                options={options}
                disabled={disabled}
                selected={(option) => answers[key] === option}
                onSelect={(option) => onChange({ [key]: answers[key] === option ? null : option })}
              />
            ))}
            <Text style={styles.heading}>Notes</Text>
            <TextInput
              accessibilityLabel="Notes"
              editable={!disabled}
              maxLength={definition.note_max_length}
              multiline
              onChangeText={(note) => onChange({ note: note || null })}
              placeholder="Anything you want to remember?"
              placeholderTextColor={colors.textMuted}
              style={styles.notes}
              textAlignVertical="top"
              value={answers.note ?? ""}
            />
          </>
        )}
      </AppCard>
    </>
  );
}

const option = {
  alignItems: "center",
  backgroundColor: colors.surfaceMuted,
  borderColor: colors.borderStrong,
  borderRadius: radius.sm,
  borderWidth: 1,
  justifyContent: "center",
  minHeight: 44
} as const;

const styles = StyleSheet.create({
  question: {
    borderTopColor: colors.border,
    borderTopWidth: 1,
    paddingTop: spacing.sm,
    gap: spacing.xs
  },
  section: { gap: spacing.sm, paddingBottom: spacing.sm },
  heading: { ...typography.cardTitle, color: colors.textPrimary },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  fill: { flex: 1 },
  help: {
    alignItems: "center",
    justifyContent: "center",
    width: 44,
    height: 44,
    borderRadius: radius.pill,
    marginRight: -spacing.sm
  },
  helpOpen: { backgroundColor: colors.primarySurface },
  hint: { ...typography.body, color: colors.textSecondary, marginBottom: spacing.xxs },
  scale: { flexDirection: "row", marginHorizontal: -spacing.sm },
  number: {
    ...option,
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radius.md,
    marginHorizontal: 2
  },
  list: { gap: spacing.xxs },
  listOption: { flexDirection: "row", gap: spacing.md, padding: spacing.sm, marginHorizontal: 0 },
  digit: { ...typography.cardTitle, color: colors.textPrimary },
  selected: { backgroundColor: colors.primaryStrong, borderColor: colors.primaryStrong },
  anchor: { ...typography.helper, color: colors.textSecondary, flex: 1 },
  picked: { color: colors.primaryStrong, fontWeight: "700" },
  right: { textAlign: "right" },
  center: { textAlign: "center" },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: spacing.xs },
  chip: { ...option, borderRadius: radius.md, paddingHorizontal: spacing.md, maxWidth: "100%" },
  label: { ...typography.bodyStrong, color: colors.textPrimary },
  inverse: { color: colors.inverseText },
  secondary: { ...typography.helper, color: colors.textSecondary },
  rotate: { transform: [{ rotate: "180deg" }] },
  notes: {
    ...typography.body,
    fontSize: 16,
    borderColor: colors.borderStrong,
    borderRadius: radius.sm,
    borderWidth: 1,
    color: colors.textPrimary,
    minHeight: 92,
    padding: spacing.md
  }
});

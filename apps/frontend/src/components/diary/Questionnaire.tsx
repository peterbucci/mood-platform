import { useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { colors, radius, spacing, typography } from "../../theme";
import type { Answers, Rating } from "../../types/diary";
import type { QuestionnaireDefinition } from "../../utils/questionnaire";
import AppCard from "../ui/AppCard";
import InfoText from "../ui/InfoText";

type Props = {
  definition: QuestionnaireDefinition;
  answers: Answers;
  disabled: boolean;
  onChange: (patch: Partial<Answers>) => void;
};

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

  return (
    <>
      {questions.map(({ key, question, hint, title, anchors }) => (
        <AppCard key={key} style={styles.question}>
          <Text accessibilityRole="header" style={styles.heading}>
            {question}
          </Text>
          <InfoText tone="helper">{hint}</InfoText>
          <View style={styles.scale}>
            {anchors.map((anchor, i) => {
              const value = (i + 1) as Rating;
              const checked = answers[key] === value;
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
                  style={[styles.number, checked && styles.selected]}
                >
                  <Text style={[styles.digit, checked && styles.inverse]}>{value}</Text>
                </Pressable>
              );
            })}
          </View>
          <View style={styles.scale}>
            <Text style={styles.anchor}>{anchors[0]}</Text>
            <Text style={[styles.anchor, styles.center]}>{anchors[3]}</Text>
            <Text style={[styles.anchor, styles.right]}>{anchors[6]}</Text>
          </View>
        </AppCard>
      ))}
      <AppCard>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Optional details"
          accessibilityState={{ expanded }}
          focusable
          onPress={() => setExpanded(!expanded)}
          style={styles.disclosure}
        >
          <Text style={styles.heading}>Optional details</Text>
          <Text style={styles.action}>{expanded ? "Hide" : "Show"}</Text>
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
  question: { padding: spacing.md },
  section: { gap: spacing.sm, paddingBottom: spacing.sm },
  heading: { ...typography.cardTitle, color: colors.textPrimary },
  scale: { flexDirection: "row", gap: spacing.xxs },
  number: { ...option, flex: 1 },
  digit: { ...typography.cardTitle, color: colors.textPrimary },
  selected: { backgroundColor: colors.primaryStrong, borderColor: colors.primaryStrong },
  anchor: { ...typography.helper, color: colors.textSecondary, flex: 1 },
  right: { textAlign: "right" },
  center: { textAlign: "center" },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: spacing.xs },
  chip: { ...option, borderRadius: radius.pill, paddingHorizontal: spacing.md },
  label: { ...typography.bodyStrong, color: colors.textPrimary },
  inverse: { color: colors.inverseText },
  disclosure: {
    alignItems: "center",
    flexDirection: "row",
    justifyContent: "space-between",
    minHeight: 44
  },
  action: { ...typography.button, color: colors.primaryStrong },
  notes: {
    ...typography.body,
    borderColor: colors.borderStrong,
    borderRadius: radius.sm,
    borderWidth: 1,
    color: colors.textPrimary,
    minHeight: 92,
    padding: spacing.md
  }
});

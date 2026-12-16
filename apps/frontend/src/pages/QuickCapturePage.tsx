import { useState } from "react";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { ScrollView, StyleSheet, Text, useWindowDimensions, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import CheckInForm from "../components/diary/CheckInForm";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import { IconBadge } from "../components/ui/Icon";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, spacing, typography } from "../theme";
import { currentQuestionnaire, questionnaireFor } from "../utils/questionnaire";

type Props = NativeStackScreenProps<RootStackParamList, "QuickCapture">;

export default function QuickCapturePage(props: Props) {
  return <Capture key={props.route.params?.promptId ?? "personal"} {...props} />;
}

function Capture({ navigation, route }: Props) {
  const { width } = useWindowDimensions();
  // One release per draft, including retries and returns from owner enrollment.
  const [definition] = useState(() => {
    const version = route.params?.promptId && route.params.questionnaireVersion;
    return version ? questionnaireFor(version) : currentQuestionnaire();
  });
  const { entries, lastSent } = usePendingCheckIns();
  const [result, setResult] = useState<{ id?: string; eventId?: string }>();
  const sentId =
    result?.id ?? (lastSent && lastSent.eventId === result?.eventId ? lastSent.entryId : undefined);
  const pending = entries.find((entry) => entry.eventId === result?.eventId);
  const needsAttention = pending && pending.status !== "pending" && pending.status !== "sending";
  const promptId = route.params?.promptId;
  const close = () => (navigation.canGoBack() ? navigation.goBack() : navigation.replace("Diary"));

  return (
    <SafeAreaView style={styles.root}>
      <ScrollView
        automaticallyAdjustKeyboardInsets
        contentContainerStyle={[styles.content, width < 360 && styles.compact]}
        keyboardShouldPersistTaps="handled"
      >
        <View style={styles.column}>
          {result ? (
            <AppCard style={styles.receipt}>
              <View style={styles.message}>
                <IconBadge
                  name={sentId || !result.eventId ? "check" : "info"}
                  tone={needsAttention ? "peach" : "mint"}
                />
                <Text accessibilityRole="alert" style={styles.status}>
                  {sentId
                    ? "Saved to your diary"
                    : !result.eventId
                      ? "Prompt skipped"
                      : needsAttention
                        ? "Saved on this device. Check your diary to finish syncing."
                        : pending
                          ? "Saved on this device. Waiting to sync."
                          : "Check your diary for sync status."}
                </Text>
              </View>
              {sentId ? (
                <AppButton
                  label="View entry"
                  onPress={() => navigation.replace("DiaryEntry", { id: sentId })}
                />
              ) : result.eventId ? (
                <AppButton label="View diary" onPress={() => navigation.popTo("Diary")} />
              ) : null}
              <AppButton label="Done" variant="outline" onPress={close} />
            </AppCard>
          ) : !definition ? (
            <AppCard tone="warning">
              <Text>Update the app to open the original questionnaire for this reminder.</Text>
              <AppButton label="Done" onPress={close} />
            </AppCard>
          ) : (
            <CheckInForm
              definition={definition}
              promptId={promptId}
              onSaved={({ id }) => setResult({ id })}
              onQueued={(eventId) => setResult({ eventId })}
              onSkipped={() => setResult({})}
              onOpenSettings={() => navigation.push("Settings", { fromCapture: true })}
              onCancel={close}
            />
          )}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.background },
  content: { alignItems: "center", padding: spacing.xl, paddingBottom: spacing.xxl },
  compact: { paddingHorizontal: spacing.md },
  column: { width: "100%", maxWidth: 660 },
  receipt: { gap: spacing.md },
  message: { alignItems: "center", gap: spacing.md, paddingVertical: spacing.lg },
  status: { ...typography.sectionTitle, color: colors.textPrimary, textAlign: "center" }
});

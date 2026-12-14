import { useState } from "react";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import CheckInForm from "../components/diary/CheckInForm";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, spacing, typography } from "../theme";
import { currentQuestionnaire } from "../utils/questionnaire";

type Props = NativeStackScreenProps<RootStackParamList, "QuickCapture">;

export default function QuickCapturePage(props: Props) {
  return <Capture key={props.route.params?.promptId ?? "personal"} {...props} />;
}

function Capture({ navigation, route }: Props) {
  // One release per draft, including retries and returns from owner enrollment.
  const [definition] = useState(currentQuestionnaire);
  const [result, setResult] = useState<{ id?: string }>();
  const promptId = route.params?.promptId;
  const close = () => (navigation.canGoBack() ? navigation.goBack() : navigation.replace("Diary"));

  return (
    <SafeAreaView style={styles.root}>
      <ScrollView
        automaticallyAdjustKeyboardInsets
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
      >
        <View style={styles.column}>
          {result ? (
            <AppCard tone="success">
              <Text accessibilityRole="alert" style={styles.status}>
                {result.id ? "Saved to your diary" : "Prompt skipped"}
              </Text>
              {result.id && (
                <AppButton
                  label="View entry"
                  onPress={() => navigation.replace("DiaryEntry", { id: result.id! })}
                />
              )}
              <AppButton label="Done" variant="outline" onPress={close} />
            </AppCard>
          ) : (
            <CheckInForm
              definition={definition}
              promptId={promptId}
              onSaved={({ id }) => setResult({ id })}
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
  content: { alignItems: "center", padding: spacing.md, paddingBottom: spacing.xxl },
  column: { width: "100%", maxWidth: 660 },
  status: { ...typography.sectionTitle, color: colors.successText }
});

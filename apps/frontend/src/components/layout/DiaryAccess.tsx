import { useState, type ReactNode } from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { colors, radius, spacing, typography } from "../../theme";
import OwnerAccessCard from "../settings/OwnerAccessCard";

// Reuse the Settings form's local, server-bound key check. Only an explicit save goes online.
export default function DiaryAccess({ children }: { children: ReactNode }) {
  const [enrolled, setEnrolled] = useState<boolean | null>(null);
  if (enrolled) return <>{children}</>;

  return (
    <SafeAreaView style={styles.root}>
      <ScrollView
        automaticallyAdjustKeyboardInsets
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={styles.content}
      >
        <View style={styles.column}>
          {enrolled === false && (
            <Text accessibilityRole="header" style={styles.title}>
              Connect your diary
            </Text>
          )}
          <View style={styles.card}>
            <OwnerAccessCard onAccessChange={setEnrolled} startWithAccess />
          </View>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.background },
  content: { flexGrow: 1, justifyContent: "center", alignItems: "center", padding: spacing.xl },
  column: { width: "100%", maxWidth: 480, gap: spacing.lg },
  title: { ...typography.title, color: colors.textPrimary },
  card: { paddingHorizontal: spacing.lg, backgroundColor: colors.surface, borderRadius: radius.lg }
});

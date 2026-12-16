import type { ReactNode } from "react";
import { useNavigation, useRoute, type RouteProp } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { ScrollView, StyleSheet, useWindowDimensions, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import type { RootStackParamList } from "../../router/AppRouter";
import { tabs, type TabName } from "../../router/destinations";
import { colors, spacing } from "../../theme";
import Header from "./Header";
import Navigation from "./Navigation";

const subpages: Partial<Record<keyof RootStackParamList, { title: string; parent: TabName }>> = {
  DiaryEntry: { title: "Entry", parent: "Diary" },
  Requests: { title: "Past requests", parent: "Health" },
  Features: { title: "Past readings", parent: "Health" },
  FeatureDetail: { title: "Reading details", parent: "Health" },
  NotFound: { title: "Page unavailable", parent: "Diary" }
};

type AppRoute = {
  [K in keyof RootStackParamList]: RouteProp<RootStackParamList, K>;
}[keyof RootStackParamList];

export default function AppLayout({ children }: { children: ReactNode }) {
  const route = useRoute<AppRoute>();
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const tab = tabs.find((item) => item.name === route.name);
  const detail = subpages[route.name];
  // The owner form opened during capture must return to that exact draft.
  const fromCapture = route.name === "Settings" && route.params?.fromCapture === true;
  const { width } = useWindowDimensions();
  const inset = { paddingHorizontal: width < 360 ? spacing.md : spacing.xl };
  const back = () => {
    if (navigation.canGoBack()) navigation.goBack();
    else navigation.replace(detail?.parent ?? "Diary");
  };

  return (
    <SafeAreaView edges={["top", "left", "right"]} style={styles.root}>
      <View style={[styles.column, inset]}>
        <Header
          title={detail?.title ?? tab?.label ?? "Diary"}
          onBack={detail || fromCapture ? back : undefined}
        />
      </View>
      <ScrollView
        style={styles.scroller}
        automaticallyAdjustKeyboardInsets
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={styles.content}
      >
        <View style={[styles.column, styles.page, inset]}>{children}</View>
      </ScrollView>
      {fromCapture ? (
        <SafeAreaView edges={["bottom"]} />
      ) : (
        <SafeAreaView edges={["bottom"]} style={styles.footer}>
          <Navigation active={detail?.parent ?? tab?.name} />
        </SafeAreaView>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.background },
  column: { width: "100%", maxWidth: 700, alignSelf: "center" },
  scroller: { flex: 1 },
  content: { paddingTop: spacing.sm, paddingBottom: spacing.xxl },
  page: { gap: spacing.md },
  footer: {
    backgroundColor: colors.surface,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border
  }
});

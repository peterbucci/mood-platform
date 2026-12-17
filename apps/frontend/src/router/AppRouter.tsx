import { useCallback, useEffect, useState, type ComponentType } from "react";
import {
  NavigationContainer,
  useNavigationContainerRef,
  type LinkingOptions
} from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { Linking, Platform } from "react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";

import AppLayout from "../components/layout/AppLayout";
import DiaryAccess from "../components/layout/DiaryAccess";
import { DIARY_DEMO } from "../config/env";
import DashboardPage from "../pages/DashboardPage";
import { DemoBanner, DemoHealth, DemoSettings } from "../pages/DemoPages";
import DiaryEntryPage from "../pages/DiaryEntryPage";
import DiaryPage from "../pages/DiaryPage";
import FeatureDetailPage from "../pages/FeatureDetailPage";
import FeaturesPage from "../pages/FeaturesPage";
import HealthPage from "../pages/HealthPage";
import NotFoundPage from "../pages/NotFoundPage";
import QuickCapturePage from "../pages/QuickCapturePage";
import RequestsPage from "../pages/RequestsPage";
import SettingsPage from "../pages/SettingsPage";
import ReminderProvider from "../reminders/ReminderProvider";
import type { ReminderParams } from "../reminders/model";
import { defaultStart } from "./destinations";
import { isAppLink, prefixes, resolveLaunch, type Launch } from "./launch";

export type RootStackParamList = {
  Dashboard: undefined;
  Diary: undefined;
  DiaryEntry: { id: string };
  QuickCapture: { promptId?: string; questionnaireVersion?: string } | undefined;
  Requests: undefined;
  Features: undefined;
  FeatureDetail: { id: string };
  Health: undefined;
  Settings: { fromCapture?: boolean; access?: boolean; watch?: boolean } | undefined;
  NotFound: undefined;
};

const Stack = createNativeStackNavigator<RootStackParamList>();

export const linking: LinkingOptions<RootStackParamList> = {
  prefixes,
  config: {
    initialRouteName: defaultStart,
    screens: {
      Dashboard: { path: "trends", alias: ["dashboard"] },
      Health: "health",
      Diary: "diary",
      DiaryEntry: "diary/:id",
      QuickCapture: "capture/:promptId?",
      Requests: "requests",
      Features: "features",
      FeatureDetail: { path: "features/:id", alias: ["features/:id/mood-label"] },
      Settings: "settings",
      NotFound: "*"
    }
  }
};

function withAppLayout<P extends object>(PageComponent: ComponentType<P>) {
  return function WrappedPage(props: P) {
    return (
      <AppLayout>
        <PageComponent {...props} />
      </AppLayout>
    );
  };
}

const DashboardScreen = withAppLayout(DashboardPage);
const HealthScreen = withAppLayout(DIARY_DEMO ? DemoHealth : HealthPage);
const DiaryScreen = withAppLayout(DiaryPage);
const DiaryEntryScreen = withAppLayout(DiaryEntryPage);
const SettingsScreen = withAppLayout(DIARY_DEMO ? DemoSettings : SettingsPage);
const NotFoundScreen = withAppLayout(NotFoundPage);
const RequestsScreen = DIARY_DEMO ? NotFoundScreen : withAppLayout(RequestsPage);
const FeaturesScreen = DIARY_DEMO ? NotFoundScreen : withAppLayout(FeaturesPage);
const FeatureDetailScreen = DIARY_DEMO ? NotFoundScreen : withAppLayout(FeatureDetailPage);

export default function AppRouter() {
  const [enrolled, setEnrolled] = useState<boolean | null>(DIARY_DEMO ? true : null);
  const [pendingUrl, setPendingUrl] = useState<string>();
  const [launch, setLaunch] = useState<Launch | undefined>(
    DIARY_DEMO ? { start: defaultStart } : undefined
  );

  // Native links received during enrollment may never appear in getInitialURL.
  // Keep the latest until React Navigation takes over. Web reads the current path.
  useEffect(() => {
    if (launch || Platform.OS === "web") return;
    const listener = Linking.addEventListener("url", ({ url }) => {
      if (isAppLink(url)) setPendingUrl(url);
    });
    return () => listener.remove();
  }, [launch]);

  useEffect(() => {
    if (!enrolled || launch) return;
    let mounted = true;
    void resolveLaunch(pendingUrl).then((result) => {
      if (mounted) setLaunch(result);
    });
    return () => {
      mounted = false;
    };
  }, [enrolled, launch, pendingUrl]);

  return (
    <SafeAreaProvider>
      {DIARY_DEMO && <DemoBanner />}
      {!enrolled ? (
        <DiaryAccess checking={enrolled === null} onAccessChange={setEnrolled} />
      ) : launch ? (
        <EnrolledRouter launch={launch} />
      ) : null}
    </SafeAreaProvider>
  );
}

function EnrolledRouter({ launch }: { launch: Launch }) {
  const navigation = useNavigationContainerRef<RootStackParamList>();
  const [ready, setReady] = useState(false);
  const open = useCallback(
    (params: ReminderParams) => {
      navigation.navigate("QuickCapture", params);
    },
    [navigation]
  );
  return (
    <ReminderProvider ready={ready} open={open} consumedId={launch.consumedId}>
      <NavigationContainer
        ref={navigation}
        onReady={() => setReady(true)}
        linking={{ ...linking, getInitialURL: () => launch.url }}
        initialState={launch.initialState}
      >
        <Stack.Navigator initialRouteName={launch.start} screenOptions={{ headerShown: false }}>
          <Stack.Group screenOptions={{ animation: "none" }}>
            <Stack.Screen name="Diary" component={DiaryScreen} />
            <Stack.Screen name="Dashboard" component={DashboardScreen} />
            <Stack.Screen name="Health" component={HealthScreen} />
            <Stack.Screen name="Settings" component={SettingsScreen} />
          </Stack.Group>
          <Stack.Screen name="DiaryEntry" component={DiaryEntryScreen} />
          <Stack.Screen
            name="QuickCapture"
            component={QuickCapturePage}
            getId={({ params }) => params?.promptId}
          />
          <Stack.Screen name="Requests" component={RequestsScreen} />
          <Stack.Screen name="Features" component={FeaturesScreen} />
          <Stack.Screen name="FeatureDetail" component={FeatureDetailScreen} />
          <Stack.Screen name="NotFound" component={NotFoundScreen} />
        </Stack.Navigator>
      </NavigationContainer>
    </ReminderProvider>
  );
}

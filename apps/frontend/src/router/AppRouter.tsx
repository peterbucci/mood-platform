import { useCallback, useState, type ComponentType } from "react";
import { NavigationContainer, useNavigationContainerRef } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { SafeAreaProvider } from "react-native-safe-area-context";

import AppLayout from "../components/layout/AppLayout";
import DashboardPage from "../pages/DashboardPage";
import DiaryEntryPage from "../pages/DiaryEntryPage";
import DiaryPage from "../pages/DiaryPage";
import FeatureDetailPage from "../pages/FeatureDetailPage";
import FeatureMoodLabelPage from "../pages/FeatureMoodLabelPage";
import FeaturesPage from "../pages/FeaturesPage";
import NotFoundPage from "../pages/NotFoundPage";
import QuickCapturePage from "../pages/QuickCapturePage";
import RequestsPage from "../pages/RequestsPage";
import SettingsPage from "../pages/SettingsPage";
import ReminderProvider from "../reminders/ReminderProvider";

export type RootStackParamList = {
  Dashboard: undefined;
  Diary: undefined;
  DiaryEntry: { id: string };
  QuickCapture: { promptId?: string; questionnaireVersion?: string } | undefined;
  Requests: undefined;
  Features: undefined;
  FeatureDetail: { id: string; refreshAt?: number };
  FeatureMoodLabel: { id: string };
  Settings: { fromCapture: boolean } | undefined;
  NotFound: undefined;
};

const Stack = createNativeStackNavigator<RootStackParamList>();

const linking = {
  prefixes: ["mood-platform://", "http://localhost:19006"],
  config: {
    screens: {
      Dashboard: "dashboard",
      Diary: "diary",
      DiaryEntry: "diary/:id",
      QuickCapture: "capture/:promptId?",
      Requests: "requests",
      Features: "features",
      FeatureDetail: "features/:id",
      FeatureMoodLabel: "features/:id/mood-label",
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
const DiaryScreen = withAppLayout(DiaryPage);
const DiaryEntryScreen = withAppLayout(DiaryEntryPage);
const RequestsScreen = withAppLayout(RequestsPage);
const FeaturesScreen = withAppLayout(FeaturesPage);
const FeatureDetailScreen = withAppLayout(FeatureDetailPage);
const FeatureMoodLabelScreen = withAppLayout(FeatureMoodLabelPage);
const SettingsScreen = withAppLayout(SettingsPage);
const NotFoundScreen = withAppLayout(NotFoundPage);

export default function AppRouter() {
  const navigation = useNavigationContainerRef<RootStackParamList>();
  const [ready, setReady] = useState(false);
  const open = useCallback(
    (params: { promptId: string; questionnaireVersion: string }) => {
      navigation.navigate("QuickCapture", params);
    },
    [navigation]
  );
  return (
    <SafeAreaProvider>
      <ReminderProvider ready={ready} open={open}>
        <NavigationContainer ref={navigation} onReady={() => setReady(true)} linking={linking}>
          <Stack.Navigator initialRouteName="Diary" screenOptions={{ headerShown: false }}>
            <Stack.Screen name="Dashboard" component={DashboardScreen} />
            <Stack.Screen name="Diary" component={DiaryScreen} />
            <Stack.Screen name="DiaryEntry" component={DiaryEntryScreen} />
            <Stack.Screen
              name="QuickCapture"
              component={QuickCapturePage}
              getId={({ params }) => params?.promptId}
            />
            <Stack.Screen name="Requests" component={RequestsScreen} />
            <Stack.Screen name="Features" component={FeaturesScreen} />
            <Stack.Screen name="FeatureDetail" component={FeatureDetailScreen} />
            <Stack.Screen name="FeatureMoodLabel" component={FeatureMoodLabelScreen} />
            <Stack.Screen
              name="Settings"
              component={SettingsScreen}
              options={({ route }) => ({
                headerShown: !!route.params?.fromCapture,
                title: "Owner access",
                headerBackTitle: "Check-in"
              })}
            />
            <Stack.Screen name="NotFound" component={NotFoundScreen} />
          </Stack.Navigator>
        </NavigationContainer>
      </ReminderProvider>
    </SafeAreaProvider>
  );
}

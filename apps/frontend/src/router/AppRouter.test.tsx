import { getStateFromPath } from "@react-navigation/native";
import { fireEvent, render } from "@testing-library/react-native";
import { Dimensions } from "react-native";
import AppRouter, { linking } from "./AppRouter";

jest.mock(
  "react-native-safe-area-context",
  () => require("react-native-safe-area-context/jest/mock").default
);
jest.mock(
  "../reminders/ReminderProvider",
  () =>
    ({ children }: { children: unknown }) =>
      children
);
// Leave the real stack, layout, tabs and back action in place. Pages have their own API tests.
jest.mock("../pages/DiaryPage", () => () => null);
jest.mock("../pages/TrendsPage", () => () => null);
jest.mock("../pages/SettingsPage", () => () => null);
jest.mock("../pages/HealthPage", () => () => null);
jest.mock("../pages/DiaryEntryPage", () => () => null);
jest.mock("../pages/FeaturesPage", () => () => null);
jest.mock("../pages/FeatureDetailPage", () => () => null);
jest.mock("../pages/RequestsPage", () => () => null);
jest.mock("../pages/QuickCapturePage", () => () => {
  const React = require("react");
  const { Pressable, Text } = require("react-native");
  const navigation = require("@react-navigation/native").useNavigation();
  const { View } = require("react-native");
  return React.createElement(
    View,
    null,
    React.createElement(
      Pressable,
      { onPress: () => navigation.goBack() },
      React.createElement(Text, null, "Cancel check-in")
    ),
    React.createElement(
      Pressable,
      { onPress: () => navigation.push("Settings", { fromCapture: true }) },
      React.createElement(Text, null, "Verify diary access")
    )
  );
});

it.each([
  ["diary/one", "DiaryEntry", "one"],
  ["features", "Features", undefined],
  ["features/one", "FeatureDetail", "one"],
  ["features/one/mood-label", "FeatureDetail", "one"],
  ["requests", "Requests", undefined],
  ["dashboard", "Dashboard", undefined],
  ["trends", "Dashboard", undefined],
  ["health", "Health", undefined],
  ["settings", "Settings", undefined],
  ["unknown/path", "NotFound", undefined]
])("opens %s with a safe route back to Diary", (path, name, id) => {
  const routes = getStateFromPath(path!, linking.config)?.routes;
  expect(routes?.map((route) => route.name)).toEqual(["Diary", name]);
  if (id) expect(routes?.[1].params).toEqual({ id });
});

it("preserves the prompt and questionnaire when opened from a reminder", () => {
  const state = getStateFromPath("capture/abc?questionnaireVersion=v1", linking.config);
  expect(state?.routes).toMatchObject([
    { name: "Diary" },
    { name: "QuickCapture", params: { promptId: "abc", questionnaireVersion: "v1" } }
  ]);
});

it("starts on Diary and returns to the selected tab after a check-in on a narrow phone", async () => {
  const window = Dimensions.get("window");
  try {
    Dimensions.set({ window: { ...window, width: 320, fontScale: 1.5 } });
    const screen = await render(<AppRouter />);
    expect(await screen.findByRole("tab", { name: "Diary", selected: true })).toBeTruthy();
    for (const label of ["Diary", "Trends", "Health", "Settings", "Diary"]) {
      await fireEvent.press(screen.getByRole("tab", { name: label }));
      expect(screen.getAllByRole("tab")).toHaveLength(4);
      expect(screen.getByRole("tab", { name: label, selected: true })).toBeTruthy();
      expect(screen.getByRole("header", { name: label })).toBeTruthy();
      await fireEvent.press(screen.getByRole("button", { name: "Check in" }));
      if (label === "Settings") {
        await fireEvent.press(screen.getByText("Verify diary access"));
        expect(screen.queryByRole("tab")).toBeNull();
        await fireEvent.press(screen.getByRole("button", { name: "Back" }));
      }
      await fireEvent.press(screen.getByText("Cancel check-in"));
      expect(screen.getByRole("tab", { name: label, selected: true })).toBeTruthy();
    }
  } finally {
    Dimensions.set({ window });
  }
}, 90000);

import { fireEvent, render } from "@testing-library/react-native";
import { Dimensions } from "react-native";

import { apiGet } from "../api/client";
import { createApiError } from "../api/errors";
import examples from "../utils/fixtures/wearableSignals.json";
import { initialAnswers } from "../utils/questionnaire";
import DiaryEntryPage from "./DiaryEntryPage";
import FeatureDetailPage from "./FeatureDetailPage";
import HealthPage from "./HealthPage";

jest.mock("../api/client");
jest.mock("expo-crypto", () => ({ randomUUID: jest.fn() }));
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));

const get = jest.mocked(apiGet);
const entry = {
  ...initialAnswers(),
  id: "first",
  schema_version: 1,
  questionnaire_version: "v1",
  observed_at: examples.current.cutoff,
  pleasantness: 6,
  note: "synthetic note",
  source: "personal"
};
const snapshot = { ...examples.current, entry_id: entry.id, status: "partial" };
const navigation = { navigate: jest.fn() } as never;
const route = { key: "detail", name: "DiaryEntry" as const, params: { id: entry.id } };
const windowSize = Dimensions.get("window");

beforeEach(() => {
  jest.resetAllMocks();
  Dimensions.set({ window: { ...windowSize, width: 320, fontScale: 1.5 } });
});
afterEach(() => Dimensions.set({ window: windowSize }));

async function openEntry() {
  const view = await render(<DiaryEntryPage navigation={navigation} route={route} />);
  const toggle = await view.findByRole("button", { name: "Watch readings", expanded: false });
  expect(get).toHaveBeenCalledTimes(1);
  await fireEvent.press(toggle);
  expect(get).toHaveBeenLastCalledWith("/diary/first/snapshot", {
    signal: expect.any(AbortSignal)
  });
  return view;
}

function openHealth() {
  return render(<HealthPage navigation={navigation} route={{ key: "health", name: "Health" }} />);
}

function checkOrder(view: Awaited<ReturnType<typeof render>>) {
  const labels = view.getAllByRole("button").map((button) => button.props.accessibilityLabel);
  const index = labels.indexOf("Activity");
  expect(labels.slice(index, index + 4)).toEqual([
    "Activity",
    "Heart rate and recovery",
    "Sleep",
    "Source and coverage"
  ]);
}

it("keeps partial readings separate from answers and shows coverage on demand", async () => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce(snapshot);
  const view = await openEntry();
  expect(await view.findByText(/Some readings are missing/)).toBeTruthy();
  checkOrder(view);
  expect(view.getByText("6 / 7")).toBeTruthy();
  expect(view.getByText("0 steps")).toBeTruthy();
  expect(view.getByText("72.5 bpm")).toBeTruthy();
  expect(view.getByText("7h 08m")).toBeTruthy();
  expect(view.queryByText(/24 min/)).toBeNull();
  const activity = view.getByRole("button", { name: "Activity", expanded: false });
  expect(activity.props.accessibilityValue).toEqual({ text: "0 steps" });
  await fireEvent.press(activity);
  expect(view.getByLabelText("Steps, 0")).toBeTruthy();
  expect(view.getByText(/Based on 24 minutes/)).toBeTruthy();
  await fireEvent.press(view.getByRole("button", { name: "Sleep" }));
  expect(view.getByText(/Last main sleep ended/)).toBeTruthy();
  expect(view.getByRole("button", { name: "Activity", expanded: true })).toBeTruthy();
  await fireEvent.press(view.getByRole("button", { name: "Source and coverage" }));
  expect(view.getByLabelText("Average heart rate, Wearable · 24 min (80%)")).toBeTruthy();
  expect(view.getByLabelText("Sleep duration, Wearable · 100%")).toBeTruthy();
  expect(view.getByText("Start time")).toBeTruthy();
  expect(view.queryByText(/test-watch|steps_per_observed|predictors|bedtime/)).toBeNull();
  expect(get).toHaveBeenCalledTimes(2);
});

it("selects only the latest saved entry on Health and never shows its answers", async () => {
  get.mockResolvedValueOnce({ status: "disconnected" }).mockResolvedValueOnce({
    ...snapshot,
    status: "available",
    signals: {
      ...snapshot.signals,
      steps: { ...snapshot.signals.steps, coverage: 1, observed_minutes: 30 },
      heart_rate: { ...snapshot.signals.heart_rate, coverage: 1, observed_minutes: 30 }
    }
  });
  const view = await openHealth();
  await fireEvent.press(await view.findByRole("button", { name: "Latest check-in" }));
  expect(await view.findByText("0 steps")).toBeTruthy();
  checkOrder(view);
  expect(
    view.queryByText(/synthetic note|6 \/ 7|pleasantness|Some readings are missing/i)
  ).toBeNull();
  expect(get.mock.calls.map(([path]) => path)).toEqual([
    "/wearables/status",
    "/diary/snapshots/latest"
  ]);
});

it("does not guess a reading for an empty or legacy-only diary", async () => {
  get.mockResolvedValueOnce({ status: "demo" }).mockResolvedValueOnce(null);
  const view = await openHealth();
  await fireEvent.press(await view.findByText("Latest check-in"));
  expect(await view.findByText(/No saved check-ins/)).toBeTruthy();
  expect(get).toHaveBeenCalledTimes(2);
});

it("explains when watch readings were never set up for a check-in", async () => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce({
    ...snapshot,
    status: "pending",
    extractor_version: null,
    signals: null
  });
  const view = await openEntry();
  expect(await view.findByText(/weren’t set up/)).toBeTruthy();
  expect(view.queryByText(/still pending/)).toBeNull();
});

it("distinguishes permission gaps and empty readings from zero", async () => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce({
    ...examples.missing,
    status: "missing",
    entry_id: entry.id
  });
  const view = await openEntry();
  expect(await view.findByText(/No watch readings were recorded/)).toBeTruthy();
  expect(view.getAllByText("No reading")).toHaveLength(3);
  await fireEvent.press(view.getByRole("button", { name: "Heart rate and recovery" }));
  expect(view.getByText(/Permission/)).toBeTruthy();
  expect(view.queryByText(/0 steps|0 bpm|0 min/)).toBeNull();
  expect(view.getByText("Correct entry")).toBeEnabled();
});

it.each([
  ["pending", /still pending/],
  ["unavailable", /aren’t available/]
] as const)("hides any measurements when the snapshot is %s", async (status, message) => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce({ ...snapshot, status });
  const view = await openEntry();
  expect(await view.findByText(message)).toBeTruthy();
  expect(view.queryByText("0 steps")).toBeNull();
  expect(view.getByText("Correct entry")).toBeEnabled();
});

it.each([{ entry_id: "other" }, { cutoff: "2026-01-15T10:01:00Z" }])(
  "rejects a mismatched snapshot and retries only the selected check-in (%#)",
  async (mismatch) => {
    get
      .mockResolvedValueOnce(entry)
      .mockResolvedValueOnce({ ...snapshot, ...mismatch })
      .mockResolvedValueOnce(snapshot);
    const view = await openEntry();
    const retry = await view.findByText("Retry readings");
    expect(view.queryByText("0 steps")).toBeNull();
    expect(view.getByText("Correct entry")).toBeEnabled();
    await fireEvent.press(retry);
    expect(await view.findByText("0 steps")).toBeTruthy();
    expect(get.mock.calls.map(([path]) => path)).toEqual([
      "/diary/first",
      "/diary/first/snapshot",
      "/diary/first/snapshot"
    ]);
  }
);

it("aborts a collapsed read and keeps access failures local", async () => {
  get
    .mockResolvedValueOnce(entry)
    .mockReturnValueOnce(new Promise(() => {}))
    .mockRejectedValueOnce(createApiError({ status: 401, message: "private error" }));
  const view = await openEntry();
  const signal = get.mock.calls[1][1]?.signal;
  await fireEvent.press(view.getByRole("button", { name: "Watch readings", expanded: true }));
  expect(signal?.aborted).toBe(true);
  await fireEvent.press(view.getByText("Watch readings"));
  expect(await view.findByText(/Verify your owner key/)).toBeTruthy();
  expect(view.queryByText("private error")).toBeNull();
  expect(view.getByText("Correct entry")).toBeEnabled();
});

it("puts only safe additional measurements in Other, after known archive groups", async () => {
  get.mockResolvedValueOnce({
    ...examples.legacy,
    data: {
      ...examples.legacy.data,
      notes: "private note",
      signals: {
        light_movement: { value: 32, unit: "minutes" },
        device_id: { value: 789, unit: "steps" }
      }
    }
  });
  const view = await render(
    <FeatureDetailPage
      navigation={navigation}
      route={{ key: "past", name: "FeatureDetail", params: { id: examples.legacy.id } }}
    />
  );
  await view.findByText("1,234 steps");
  expect(view.getAllByRole("button").map((button) => button.props.accessibilityLabel)).toEqual([
    "Activity",
    "Heart rate and recovery",
    "Sleep",
    "Other readings",
    "Source and coverage"
  ]);
  await fireEvent.press(view.getByRole("button", { name: "Other readings" }));
  expect(view.getByLabelText("Other reading 1, 32 min")).toBeTruthy();
  await fireEvent.press(view.getByRole("button", { name: "Source and coverage" }));
  expect(view.queryByText(/private|light_movement|device|789|experimental/)).toBeNull();
});

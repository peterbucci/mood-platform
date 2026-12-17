import { act, fireEvent, render } from "@testing-library/react-native";
import { AppState, Dimensions, Platform } from "react-native";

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
const ready = { state: "ready", received_later: false };
const waiting = { state: "waiting", received_later: false };
const delayed = {
  ...snapshot,
  signals: {
    ...snapshot.signals,
    heart_rate: { ...examples.missing.signals.heart_rate, missing_reason: "absent" }
  },
  watch_status: { steps: ready, heart_rate: waiting, sleep: ready }
};
const arrived = {
  ...snapshot,
  signals: {
    ...snapshot.signals,
    heart_rate: { ...snapshot.signals.heart_rate, available_at: "2026-01-15T10:04:00Z" }
  },
  watch_status: { ...delayed.watch_status, heart_rate: { ...ready, received_later: true } }
};
const stepCoverage = "Recorded for 24 of 30 minutes. Activity in the other 6 minutes is unknown.";
const spokenSteps = `0 steps. ${stepCoverage}`;
const navigation = { navigate: jest.fn() } as never;
const route = { key: "detail", name: "DiaryEntry" as const, params: { id: entry.id } };
const windowSize = Dimensions.get("window");
const initialAppState = AppState.currentState;

beforeEach(() => {
  jest.resetAllMocks();
  AppState.currentState = "active";
  Dimensions.set({ window: { ...windowSize, width: 320, fontScale: 1.5 } });
});
afterEach(() => {
  AppState.currentState = initialAppState;
  Dimensions.set({ window: windowSize });
});

async function openEntry() {
  const view = await render(<DiaryEntryPage navigation={navigation} route={route} />);
  const toggle = await view.findByRole("button", { name: "Watch readings", expanded: false });
  expect(get).toHaveBeenCalledTimes(1);
  await fireEvent.press(toggle);
  expect(get).toHaveBeenLastCalledWith("/diary/first/readings", {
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
  expect(await view.findAllByText("24 of 30 minutes")).toHaveLength(2);
  checkOrder(view);
  expect(view.getByText("6 / 7")).toBeTruthy();
  expect(view.getByText("0 steps")).toBeTruthy();
  expect(view.getByText("72.5 bpm")).toBeTruthy();
  expect(view.getByText("7 hr 8 min")).toBeTruthy();
  expect(view.queryByText("Start time")).toBeNull();
  const activity = view.getByRole("button", { name: "Activity", expanded: false });
  expect(activity.props.accessibilityValue).toEqual({
    text: spokenSteps
  });
  expect(
    view.getByRole("button", { name: "Heart rate and recovery" }).props.accessibilityValue.text
  ).toBe("72.5 beats per minute. Average based on 24 of 30 minutes.");
  expect(view.getByRole("button", { name: "Sleep" }).props.accessibilityValue.text).toBe(
    "7 hours 8 minutes"
  );
  await fireEvent.press(activity);
  expect(view.getByLabelText(spokenSteps)).toBeTruthy();
  expect(view.getByText(stepCoverage)).toBeTruthy();
  await fireEvent.press(view.getByRole("button", { name: "Sleep" }));
  expect(view.getByText(/Last main sleep ended/)).toBeTruthy();
  expect(view.getByRole("button", { name: "Activity", expanded: true })).toBeTruthy();
  await fireEvent.press(view.getByRole("button", { name: "Source and coverage" }));
  expect(view.getByLabelText("Average heart rate, Wearable · 24 of 30 minutes")).toBeTruthy();
  expect(view.getByLabelText("Sleep duration, Wearable · Main sleep recorded")).toBeTruthy();
  expect(view.getByText("Start time")).toBeTruthy();
  expect(view.queryByText(/test-watch|steps_per_observed|predictors|bedtime/)).toBeNull();
  expect(get).toHaveBeenCalledTimes(2);
});

it("includes the value and incomplete coverage in the accessible name on web", async () => {
  const platform = jest.replaceProperty(Platform, "OS", "web");
  try {
    get.mockResolvedValueOnce(entry).mockResolvedValueOnce(snapshot);
    const view = await openEntry();
    const button = await view.findByRole("button", {
      name: `Activity, ${spokenSteps}`,
      expanded: false
    });
    await fireEvent.press(button);
    expect(view.getByRole("button", { name: "Activity", expanded: true })).toBeTruthy();
    expect(view.getByLabelText(spokenSteps)).toBeTruthy();
  } finally {
    platform.restore();
  }
});

it("keeps old and sparse values visible with the same warning in the summary and details", async () => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce({
    ...snapshot,
    signals: {
      ...snapshot.signals,
      steps: {
        ...snapshot.signals.steps,
        value: 12.7,
        coverage: 0.1,
        observed_minutes: 3,
        missing_reason: "insufficient_coverage"
      },
      heart_rate: {
        ...snapshot.signals.heart_rate,
        value: 83.219,
        latest_at: "2026-01-15T09:53:00Z",
        missing_reason: "stale"
      }
    }
  });
  const view = await openEntry();
  expect(await view.findByText("Out of date")).toBeTruthy();
  expect(view.getByText("83.2 bpm")).toBeTruthy();
  expect(view.getByText("13 steps")).toBeTruthy();
  expect(view.getByText("Limited data")).toBeTruthy();
  const heart = view.getByRole("button", { name: "Heart rate and recovery" });
  expect(heart.props.accessibilityValue.text).toMatch(
    /83.2 beats per minute.*24 of 30 minutes.*out of date/
  );
  const activity = view.getByRole("button", { name: "Activity" });
  expect(activity.props.accessibilityValue.text).toMatch(
    /13 steps.*3 of 30 minutes.*Too few minutes/
  );
  await fireEvent.press(heart);
  await fireEvent.press(activity);
  expect(
    view.getByLabelText(/Average heart rate, 83.2 beats per minute.*out of date/)
  ).toBeTruthy();
  expect(view.getByLabelText(/13 steps.*3 of 30 minutes.*Too few minutes/)).toBeTruthy();
  expect(view.queryByText(/insufficient_coverage|stale|missing_reason/)).toBeNull();
});

it("does not substitute a full period when Health has only a few minutes of data", async () => {
  get.mockResolvedValueOnce({ status: "demo" }).mockResolvedValueOnce({
    ...snapshot,
    signals: {
      ...snapshot.signals,
      steps: { ...snapshot.signals.steps, value: 0.25 },
      heart_rate: { ...snapshot.signals.heart_rate, value: 76.357, source: "private-source" },
      secret: { unit: "steps", value: 8109 },
      unknown_reading: { value: 329, unit: "private-unit" }
    },
    note: "private note",
    debug: { key: "raw key" }
  });
  const view = await openHealth();
  await fireEvent.press(await view.findByText("Latest check-in"));
  expect(await view.findByText("<1 step")).toBeTruthy();
  expect(view.getByText("76.4 bpm")).toBeTruthy();
  expect(view.getByRole("button", { name: "Activity" }).props.accessibilityValue.text).toMatch(
    /less than 1 step.*24 of 30 minutes/
  );
  await fireEvent.press(view.getByRole("button", { name: "Other readings" }));
  await fireEvent.press(view.getByRole("button", { name: "Source and coverage" }));
  expect(view.getByText("This reading isn’t supported.")).toBeTruthy();
  expect(view.queryByText(/private|unknown_reading|secret|8109|329|raw key/)).toBeNull();
  expect(view.queryByLabelText(/private|unknown_reading|secret|8109|329|raw key/)).toBeNull();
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
  expect(view.queryByText(/synthetic note|6 \/ 7|pleasantness|24 of 30 minutes/i)).toBeNull();
  expect(view.getByRole("button", { name: "Activity" }).props.accessibilityValue.text).toBe(
    "0 steps"
  );
  await fireEvent.press(view.getByRole("button", { name: "Heart rate and recovery" }));
  expect(
    view.getByLabelText(/Average heart rate, 72.5 beats per minute.*30 of 30 minutes/)
  ).toBeTruthy();
  expect(get.mock.calls.map(([path]) => path)).toEqual([
    "/wearables/status",
    "/diary/readings/latest"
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

it("keeps readings, ratings and edits available while only one signal waits", async () => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce(delayed);
  const view = await openEntry();
  expect(await view.findByText("Waiting for watch data")).toBeTruthy();
  expect(view.getByText("0 steps")).toBeTruthy();
  expect(view.getByText("7 hr 8 min")).toBeTruthy();
  expect(view.getByText("6 / 7")).toBeTruthy();
  expect(view.getByText("Correct entry")).toBeEnabled();
  expect(view.queryByText(/72.5 bpm|0 bpm|No permission|upload/i)).toBeNull();
  const heart = view.getByRole("button", { name: "Heart rate and recovery" });
  expect(heart.props.accessibilityValue.text).toBe("Waiting for watch data");
  await fireEvent.press(heart);
  expect(
    view.getByLabelText(/Average heart rate, Waiting for watch data.*saved.*24 hours/)
  ).toBeTruthy();
  expect(get).toHaveBeenCalledTimes(2);
});

it("refreshes stored readings on return and ignores work cancelled in the background", async () => {
  const events = jest.spyOn(AppState, "addEventListener").mockReturnValue({ remove: jest.fn() });
  try {
    let stale!: (value: typeof delayed) => void;
    get
      .mockResolvedValueOnce(entry)
      .mockReturnValueOnce(
        new Promise((resolve) => {
          stale = resolve;
        })
      )
      .mockResolvedValueOnce(arrived);
    const view = await openEntry();
    const onChange = events.mock.calls.find(([type]) => type === "change")![1] as (
      state: string
    ) => void;
    await act(async () => onChange("background"));
    expect(get.mock.calls[1][1]?.signal?.aborted).toBe(true);
    await act(async () => onChange("active"));
    await act(async () => stale(delayed));
    expect(await view.findByText("72.5 bpm")).toBeTruthy();
    expect(view.getByText(/Received after check-in/)).toBeTruthy();
    expect(view.queryByText("Waiting for watch data")).toBeNull();
    expect(
      view.getByRole("button", { name: "Heart rate and recovery" }).props.accessibilityValue.text
    ).toMatch(/72.5 beats per minute.*Received after check-in.*24 of 30 minutes/);
    expect(get.mock.calls.map(([path]) => path)).toEqual([
      "/diary/first",
      "/diary/first/readings",
      "/diary/first/readings"
    ]);
  } finally {
    events.mockRestore();
  }
});

it("polls only the open, unresolved Health card without overlapping requests", async () => {
  jest.useFakeTimers();
  try {
    let settle!: (value: typeof arrived) => void;
    get
      .mockResolvedValueOnce({ status: "connected" })
      .mockResolvedValueOnce(delayed)
      .mockReturnValueOnce(
        new Promise((resolve) => {
          settle = resolve;
        })
      );
    const view = await openHealth();
    await fireEvent.press(await view.findByText("Latest check-in"));
    expect(await view.findByText("Waiting for watch data")).toBeTruthy();
    await act(async () => jest.advanceTimersByTime(90_000));
    expect(get).toHaveBeenCalledTimes(3);
    expect(get.mock.calls[2][0]).toBe("/diary/readings/latest");
    expect(view.getByText("0 steps")).toBeTruthy();
    await act(async () => settle(arrived));
    expect(view.getByText("72.5 bpm")).toBeTruthy();
    expect(view.getByText(/Received after check-in/)).toBeTruthy();
    await act(async () => jest.advanceTimersByTime(90_000));
    expect(get).toHaveBeenCalledTimes(3);
  } finally {
    jest.useRealTimers();
  }
});

it("keeps the last values on a failed refresh and clears them when access ends", async () => {
  jest.useFakeTimers();
  try {
    get
      .mockResolvedValueOnce(entry)
      .mockResolvedValueOnce(delayed)
      .mockRejectedValueOnce(createApiError({ status: 503, message: "private" }))
      .mockRejectedValueOnce(createApiError({ status: 401, message: "private" }));
    const view = await openEntry();
    await view.findByText("Waiting for watch data");
    await act(async () => jest.advanceTimersByTime(30_000));
    expect(view.getByText(/Showing the last readings/)).toBeTruthy();
    expect(view.getByText("0 steps")).toBeTruthy();
    await fireEvent.press(view.getByText("Retry readings"));
    expect(await view.findByText(/Verify your owner key/)).toBeTruthy();
    expect(view.queryByText(/private|0 steps|Waiting for watch data/)).toBeNull();
    expect(view.getByText("Correct entry")).toBeEnabled();
  } finally {
    jest.useRealTimers();
  }
});

it("stops refreshing when the readings card closes", async () => {
  jest.useFakeTimers();
  try {
    get.mockResolvedValueOnce(entry).mockResolvedValueOnce(delayed);
    const view = await openEntry();
    await view.findByText("Waiting for watch data");
    await fireEvent.press(view.getByText("Watch readings"));
    await act(async () => jest.advanceTimersByTime(90_000));
    expect(get).toHaveBeenCalledTimes(2);
  } finally {
    jest.useRealTimers();
  }
});

it.each([
  ["waiting", "Waiting for watch data"],
  ["disabled", "Watch sync is off"],
  ["denied", "No permission"],
  ["unsupported", "Not supported"],
  ["temporary_error", "Watch sync delayed"],
  ["reconnect_required", "Reconnect Google Health"],
  ["disconnected", "Watch disconnected"],
  ["expired", "No reading after 24 hours"]
])("explains %s when measurements are unavailable", async (state, message) => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce({
    ...snapshot,
    signals: null,
    status: state === "expired" ? "missing" : "pending",
    watch_status: { steps: { state, received_later: false }, heart_rate: waiting, sleep: waiting }
  });
  const view = await openEntry();
  const activity = await view.findByRole("button", { name: "Activity" });
  expect(activity.props.accessibilityValue.text).toBe(message);
  expect(
    view.queryByText(/No watch readings were available|still pending|0 steps|0 bpm/)
  ).toBeNull();
  expect(view.getByText("Correct entry")).toBeEnabled();
});

it("shows partial values at expiry and keeps internal errors out of the UI", async () => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce({
    ...snapshot,
    signals: {
      ...snapshot.signals,
      steps: {
        ...snapshot.signals.steps,
        latest_at: "2026-01-15T09:54:00Z",
        missing_reason: "stale"
      }
    },
    watch_status: {
      steps: { state: "expired", received_later: false },
      heart_rate: { state: "temporary_error", received_later: false, message: "sensitive" },
      sleep: { state: "sensitive", received_later: "sensitive" }
    }
  });
  const view = await openEntry();
  expect(await view.findByText("Partial reading")).toBeTruthy();
  expect(view.getByText("0 steps")).toBeTruthy();
  expect(view.getByText("Watch sync delayed")).toBeTruthy();
  expect(view.getByText("72.5 bpm")).toBeTruthy();
  await fireEvent.press(view.getByRole("button", { name: "Activity" }));
  expect(
    view.getByLabelText(/0 steps.*24-hour.*24 of 30 minutes.*more than 5 minutes old/)
  ).toBeTruthy();
  expect(view.queryByText(/sensitive|temporary_error|expired|Waiting for watch data/i)).toBeNull();
});

it("distinguishes permission gaps and empty readings from zero", async () => {
  get.mockResolvedValueOnce(entry).mockResolvedValueOnce({
    ...examples.missing,
    status: "missing",
    entry_id: entry.id
  });
  const view = await openEntry();
  expect(await view.findByText(/No watch readings were available/)).toBeTruthy();
  expect(view.getByText("No reading")).toBeTruthy();
  expect(view.getByText("No permission")).toBeTruthy();
  expect(view.getByText("Not supported")).toBeTruthy();
  await fireEvent.press(view.getByRole("button", { name: "Heart rate and recovery" }));
  expect(
    view.getByLabelText(
      "Average heart rate, No reading. Permission to read this data wasn’t granted."
    )
  ).toBeTruthy();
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
      "/diary/first/readings",
      "/diary/first/readings"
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
  expect(view.getByLabelText("Other reading 1, 32 minutes")).toBeTruthy();
  await fireEvent.press(view.getByRole("button", { name: "Source and coverage" }));
  expect(view.queryByText(/private|light_movement|device|789|experimental/)).toBeNull();
});

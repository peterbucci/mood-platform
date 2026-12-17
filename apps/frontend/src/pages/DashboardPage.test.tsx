import { act, fireEvent, render, within } from "@testing-library/react-native";
import { AppState, Dimensions } from "react-native";

import {
  getDiarySummary,
  getWatchCoverage,
  type DiarySummary,
  type SummaryDays,
  type SummaryEntry
} from "../api/diarySummary";
import { createApiError } from "../api/errors";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import { currentQuestionnaire, initialAnswers } from "../utils/questionnaire";
import DashboardPage from "./DashboardPage";

jest.mock("../api/diarySummary");
jest.mock("../hooks/usePendingCheckIns", () => ({ usePendingCheckIns: jest.fn() }));
let mockFocused = true;
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) =>
    require("react").useEffect(() => (mockFocused ? effect() : undefined), [effect, mockFocused])
}));

const entry: SummaryEntry = {
  ...initialAnswers(),
  id: "first",
  observed_at: "2026-12-14T12:15:00Z",
  local_date: "2026-12-14",
  schema_version: 1,
  questionnaire_version: currentQuestionnaire().version,
  revision: 1,
  source: "personal",
  pleasantness: 1,
  energy: 4,
  label_category_key: null,
  label_emotion: null
};
const legacy: SummaryEntry = {
  ...entry,
  ...initialAnswers(),
  id: "legacy",
  schema_version: 0,
  source: "legacy",
  questionnaire_version: null,
  label_category_key: "calm",
  label_emotion: "Peaceful"
};
const otherVersion: SummaryEntry = {
  ...entry,
  id: "other",
  questionnaire_version: "other",
  pleasantness: 6
};
function summary(rows: SummaryEntry[], days: SummaryDays = 7): DiarySummary {
  return {
    start_date: { 7: "2026-12-11", 14: "2026-12-04", 30: "2026-11-18" }[days],
    end_date: "2026-12-17",
    time_zone: "America/New_York",
    rows
  };
}
const queue = {
  enqueue: undefined,
  accessChanged: jest.fn(),
  entries: [],
  syncVersion: 0,
  storageError: false,
  retryEntry: jest.fn(),
  deleteEntry: jest.fn()
};
const navigate = jest.fn();

function trends() {
  return (
    <DashboardPage
      route={{ key: "trends", name: "Dashboard", params: undefined }}
      navigation={{ navigate } as never}
    />
  );
}

const initialAppState = AppState.currentState;
beforeEach(() => {
  jest.resetAllMocks();
  AppState.currentState = "active";
  mockFocused = true;
  jest.mocked(usePendingCheckIns).mockReturnValue(queue);
});

afterEach(() => {
  AppState.currentState = initialAppState;
  jest.restoreAllMocks();
});

it("uses the last range selected and ignores a stale result or a late failure", async () => {
  let first!: (rows: DiarySummary) => void;
  let fail!: (error: Error) => void;
  const read = jest
    .mocked(getDiarySummary)
    .mockReturnValueOnce(
      new Promise((resolve) => {
        first = resolve;
      })
    )
    .mockReturnValueOnce(
      new Promise((_, reject) => {
        fail = reject;
      })
    )
    .mockResolvedValueOnce(summary([entry], 30));
  const screen = await render(trends());
  await fireEvent.press(screen.getByLabelText("Last 14 days"));
  expect(read.mock.calls[0][1].aborted).toBe(true);
  await fireEvent.press(screen.getByLabelText("Last 30 days"));
  expect(read.mock.calls[1][1].aborted).toBe(true);
  await fireEvent.press(screen.getByLabelText("Last 30 days"));
  expect(read.mock.calls.map(([days]) => days)).toEqual([7, 14, 30]);
  await act(async () => {
    first(summary([]));
    fail(new Error("old range"));
  });
  expect(screen.getByText("1 synced check-in")).toBeTruthy();
  expect(screen.getByText("Nov 18–Dec 17")).toBeTruthy();
  expect(screen.getByText("Check-ins on 1 of 30 days")).toBeTruthy();
  expect(screen.queryByText("Try again")).toBeNull();
});

it("refreshes edits and deletions on focus while keeping the selected range and rating", async () => {
  const read = jest
    .mocked(getDiarySummary)
    .mockResolvedValueOnce(summary([]))
    .mockResolvedValueOnce(summary([entry], 14))
    .mockResolvedValueOnce(summary([{ ...entry, revision: 2, energy: 6 }], 14))
    .mockResolvedValueOnce(summary([], 14));
  const screen = await render(trends());
  await fireEvent.press(await screen.findByLabelText("Last 14 days"));
  expect(await screen.findByRole("radio", { name: /^Pleasantness,/ })).toBeChecked();
  await fireEvent.press(screen.getByRole("radio", { name: /^Energy,/ }));
  expect(screen.getByLabelText(/^Latest rating, .*4 of 7, Moderate energy$/)).toBeTruthy();
  async function returnToTrends() {
    mockFocused = false;
    await screen.rerender(trends());
    mockFocused = true;
    await screen.rerender(trends());
  }
  await returnToTrends();
  expect(await screen.findByLabelText(/^Latest rating, .*6 of 7, A lot of energy$/)).toBeTruthy();
  await returnToTrends();
  expect(await screen.findByText("No ratings in the last 14 days")).toBeTruthy();
  expect(read.mock.calls.map(([days]) => days)).toEqual([7, 14, 14, 14]);
});

it("stops a hidden request, reloads once on resume and cancels on unmount", async () => {
  const events = jest.spyOn(AppState, "addEventListener").mockReturnValue({ remove: jest.fn() });
  const read = jest.mocked(getDiarySummary).mockReturnValue(new Promise(() => {}));
  const screen = await render(trends());
  const change = events.mock.calls.find(([type]) => type === "change")![1] as (
    state: string
  ) => void;
  await act(async () => change("background"));
  expect(read.mock.calls[0][1].aborted).toBe(true);
  await act(async () => {
    change("active");
    change("active");
  });
  expect(read).toHaveBeenCalledTimes(2);
  await screen.unmount();
  expect(read.mock.calls[1][1].aborted).toBe(true);
});

it("lists more than 100 check-ins newest first and opens the latest one without fetching snapshots", async () => {
  const many = Array.from({ length: 101 }, (_, i) => ({
    ...entry,
    id: String(i),
    pleasantness: i === 100 ? (7 as const) : (1 as const)
  }));
  const read = jest
    .mocked(getDiarySummary)
    .mockResolvedValueOnce(summary([]))
    .mockResolvedValueOnce(summary(many, 30));
  const screen = await render(trends());
  await fireEvent.press(screen.getByLabelText("Last 30 days"));
  expect(await screen.findByText("101 synced check-ins")).toBeTruthy();
  expect(screen.getByText(/Check-ins on 1 of 30 days/)).toBeTruthy();
  expect(screen.getByRole("image")).toHaveAccessibleName(/101 check-ins/);
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.getAllByText("Personal check-in")).toHaveLength(20);
  await fireEvent.press(
    screen.getByRole("button", { name: /^Personal check-in, Pleasantness, .*7 of 7$/ })
  );
  expect(navigate).toHaveBeenCalledWith("DiaryEntry", { id: "100" });
  for (let i = 0; i < 5; i++) await fireEvent.press(screen.getByText("Show more check-ins"));
  expect(screen.getAllByText("Personal check-in")).toHaveLength(101);
  expect(screen.queryByText("Show more check-ins")).toBeNull();
  expect(read).toHaveBeenCalledTimes(2);
});

it("waits for the complete selected range before explaining an empty diary", async () => {
  let finish!: (records: DiarySummary) => void;
  jest.mocked(getDiarySummary).mockReturnValueOnce(
    new Promise<DiarySummary>((resolve) => {
      finish = resolve;
    })
  );
  const screen = await render(trends());
  expect(getDiarySummary).toHaveBeenCalledWith(7, expect.any(AbortSignal));
  expect(screen.getByText(/Loading your ratings/)).toBeTruthy();
  expect(screen.queryByText(/No ratings in the last/)).toBeNull();
  await act(async () => finish(summary([])));
  expect(screen.getByText(/Use Check in to record how you feel/)).toBeTruthy();
  expect(screen.getByText("Dec 11–17")).toBeTruthy();
  expect(screen.getByText("Check-ins on 0 of 7 days")).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
});

it("shows a waiting message for local check-ins and reloads after sync", async () => {
  jest.mocked(usePendingCheckIns).mockReturnValue({
    ...queue,
    entries: [{ eventId: "local", observedAt: entry.observed_at, status: "pending" }]
  });
  jest
    .mocked(getDiarySummary)
    .mockResolvedValueOnce(summary([]))
    .mockResolvedValueOnce(summary([entry]));
  const screen = await render(trends());
  expect(await screen.findByText(/once your check-ins sync/)).toBeTruthy();
  expect(screen.getByText(/Check-ins on 0 of 7 days/)).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
  jest.mocked(usePendingCheckIns).mockReturnValue({ ...queue, syncVersion: 1 });
  await screen.rerender(trends());
  expect(await screen.findByLabelText(/^Latest rating, .*1 of 7,/)).toBeTruthy();
  expect(getDiarySummary).toHaveBeenCalledTimes(2);
});

it("does not convert legacy emotions or mismatched questions into ratings", async () => {
  jest.mocked(getDiarySummary).mockResolvedValueOnce(summary([legacy, otherVersion]));
  const screen = await render(trends());
  expect(await screen.findByText(/Older entries use different questions/)).toBeTruthy();
  expect(screen.getByText("Calm (1)")).toBeTruthy();
  expect(screen.queryByText(/Peaceful|6 of 7|Skipped/)).toBeNull();
  expect(screen.queryByRole("image")).toBeNull();
});

it("allows retrying a failed request without exposing the server error", async () => {
  jest
    .mocked(getDiarySummary)
    .mockRejectedValueOnce(new Error("Internal details"))
    .mockResolvedValueOnce(summary([entry]));
  const screen = await render(trends());
  expect(await screen.findByText(/You can still check in/)).toBeTruthy();
  expect(screen.queryByText("Internal details")).toBeNull();
  await fireEvent.press(screen.getByText("Try again"));
  expect(await screen.findByText("1 synced check-in")).toBeTruthy();
  expect(getDiarySummary).toHaveBeenCalledTimes(2);
});

it("opens diary access when the device needs verification", async () => {
  jest
    .mocked(getDiarySummary)
    .mockRejectedValueOnce(createApiError({ message: "Key required", status: 401 }));
  const screen = await render(trends());
  await fireEvent.press(await screen.findByText("Open diary access"));
  expect(navigate).toHaveBeenCalledWith("Settings", { access: true });
  expect(screen.queryByText("Try again")).toBeNull();
});

it("labels dates once per local day while retaining separate check-ins across a month boundary", async () => {
  const year = new Date().getFullYear();
  const morning = new Date(year, 10, 30, 8);
  const evening = new Date(year, 10, 30, 23, 55);
  const midnight = new Date(year, 11, 1, 0, 5);
  const dateLabel = (date: Date) =>
    date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  jest.mocked(getDiarySummary).mockResolvedValueOnce(
    summary([
      { ...entry, id: "morning", observed_at: morning.toISOString(), pleasantness: 6 },
      { ...entry, id: "evening", observed_at: evening.toISOString(), pleasantness: 6 },
      { ...entry, id: "midnight", observed_at: midnight.toISOString(), pleasantness: 4 }
    ])
  );
  const screen = await render(trends());
  const chart = await screen.findByRole("image");
  expect(chart).toHaveAccessibleName(/3 check-ins, earliest first/);
  expect(screen.getAllByLabelText(/^Pleasantness, .*6 of 7$/)).toHaveLength(2);
  expect(screen.getByText(dateLabel(morning))).toBeTruthy();
  expect(screen.getByText(dateLabel(midnight))).toBeTruthy();
  const labels = within(chart);
  expect(labels.getAllByText("6")).toHaveLength(1);
  expect(labels.getAllByText("4")).toHaveLength(1);
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.getAllByLabelText(/^Personal check-in, Pleasantness, .*6 of 7$/)).toHaveLength(2);
});

it("keeps skipped answers between the correct ratings and links to each original entry", async () => {
  const skipped = {
    ...entry,
    id: "middle",
    local_date: "2026-12-15",
    observed_at: "2026-12-15T12:15:00Z",
    pleasantness: null
  };
  const newest: SummaryEntry = {
    ...entry,
    id: "last",
    local_date: "2026-12-16",
    observed_at: "2026-12-16T12:15:00Z",
    pleasantness: 7
  };
  jest
    .mocked(getDiarySummary)
    .mockResolvedValueOnce(summary([entry, otherVersion, legacy, skipped, newest]));
  const screen = await render(trends());
  const plot = await screen.findByRole("image");
  expect(plot).toHaveAccessibleName(/3 check-ins, earliest first/);
  const points = screen.getAllByRole("button", { name: /^Pleasantness,/ });
  expect(points).toHaveLength(3);
  expect(points[0]).toHaveAccessibleName(/1 of 7$/);
  expect(points[1]).toHaveAccessibleName(/Skipped$/);
  expect(points[2]).toHaveAccessibleName(/7 of 7$/);
  expect(screen.getByText("—")).toBeTruthy();
  const missed = new Date(skipped.observed_at);
  expect(
    screen.getByText(
      missed.toLocaleDateString(undefined, {
        day: "numeric",
        month: "short",
        year: missed.getFullYear() === new Date().getFullYear() ? undefined : "numeric"
      })
    )
  ).toBeTruthy();
  expect(screen.queryByText(/Skipped$/)).toBeNull();
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.getAllByLabelText(/^Personal check-in, Pleasantness,/)).toHaveLength(3);
  expect(screen.getAllByText(/Older questions$/)).toHaveLength(2);
  expect(screen.queryByText(/Peaceful/)).toBeNull();
  await fireEvent.press(screen.getByText(/Skipped$/));
  expect(navigate).toHaveBeenCalledWith("DiaryEntry", { id: skipped.id });
  await fireEvent.press(screen.getByLabelText(/^Personal check-in, Pleasantness, .*7 of 7$/));
  expect(navigate).toHaveBeenLastCalledWith("DiaryEntry", { id: newest.id });
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.queryByText(/Skipped$/)).toBeNull();
});

it("switches ratings, updates optional help and shows no chart for an unanswered question", async () => {
  jest.mocked(getDiarySummary).mockResolvedValueOnce(summary([entry]));
  const screen = await render(trends());
  expect(await screen.findByRole("radio", { name: /^Pleasantness,/ })).toBeChecked();
  expect(screen.getAllByRole("radio")).toHaveLength(4);
  await fireEvent.press(screen.getByRole("radio", { name: /^Energy,/ }));
  expect(screen.getByRole("radio", { name: /^Energy,/ })).toBeChecked();
  expect(screen.getByText("Moderate energy")).toBeTruthy();
  expect(screen.queryByText(/4 · Moderate energy/)).toBeNull();
  await fireEvent.press(screen.getByLabelText("About this rating"));
  expect(screen.getByText(/4 · Moderate energy/)).toBeTruthy();
  expect(screen.getByText(/Dates follow your device/)).toBeTruthy();
  await fireEvent.press(screen.getByRole("radio", { name: /^Stress,/ }));
  expect(screen.getByText(/You skipped this question/)).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
  expect(screen.queryByText(/Moderate energy/)).toBeNull();
  expect(screen.getByText(/4 · Moderate stress/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText("About this rating"));
  expect(screen.queryByText(/Moderate stress/)).toBeNull();
  expect(getDiarySummary).toHaveBeenCalledTimes(1);
});

it("shows all three calendar spans for the same three days of history on a small screen", async () => {
  const window = Dimensions.get("window");
  Dimensions.set({ window: { ...window, width: 320, fontScale: 1.5 } });
  try {
    const rows: SummaryEntry[] = [
      {
        ...entry,
        id: "a",
        observed_at: "2026-12-15T16:00:00Z",
        local_date: "2026-12-15",
        source: "prompt",
        stress: 7
      },
      {
        ...entry,
        id: "b",
        observed_at: "2026-12-16T16:00:00Z",
        local_date: "2026-12-16",
        pleasantness: null
      },
      {
        ...entry,
        id: "c",
        observed_at: "2026-12-17T16:00:00Z",
        local_date: "2026-12-17",
        source: "retrospective",
        pleasantness: 4
      },
      {
        ...entry,
        id: "d",
        observed_at: "2026-12-17T17:00:00Z",
        local_date: "2026-12-17",
        pleasantness: null
      }
    ];
    jest.mocked(getDiarySummary).mockImplementation(async (days) => summary(rows, days));
    const screen = await render(trends());
    for (const [days, period, gap] of [
      [7, "Dec 11–17", "Dec 11–14"],
      [14, "Dec 4–17", "Dec 4–14"],
      [30, "Nov 18–Dec 17", "Nov 18–Dec 14"]
    ] as const) {
      await fireEvent.press(screen.getByLabelText(`Last ${days} days`));
      expect(await screen.findByText(period)).toBeTruthy();
      expect(screen.getByText(`Check-ins on 3 of ${days} days`)).toBeTruthy();
      expect(screen.getByText("Rated 2")).toBeTruthy();
      expect(screen.getByText("Skipped only 1")).toBeTruthy();
      expect(screen.getByText(`No check-in ${days - 3}`)).toBeTruthy();
      expect(screen.getByText("4 synced check-ins")).toBeTruthy();
      expect(screen.getByText("2 ratings · 2 skipped")).toBeTruthy();
      expect(
        screen.getByLabelText(
          `Pleasantness by day. ${gap}, No check-in. Dec 15, Rated. Dec 16, Skipped only. Dec 17, Rated`
        )
      ).toBeTruthy();
      expect(screen.getByRole("image")).toHaveAccessibleName(/Pleasantness, 1 to 7.*4 check-ins/);
      expect(screen.getByLabelText(/^Latest rating, .*4 of 7,/)).toBeTruthy();
    }
    for (const name of [
      "Pleasantness, 2 ratings",
      "Energy, 4 ratings",
      "Stress, 1 rating",
      "Emotional activation, 0 ratings"
    ]) {
      expect(screen.getByRole("radio", { name })).toBeTruthy();
    }
    await fireEvent.press(screen.getByRole("radio", { name: "Energy, 4 ratings" }));
    expect(screen.getByLabelText(/Energy by day.*Dec 15–17, Rated$/)).toBeTruthy();
    expect(screen.getByText("4 ratings")).toBeTruthy();
    expect(screen.getByText(/Check-ins on 3 of 30 days/)).toBeTruthy();
    await fireEvent.press(screen.getByText("View check-ins"));
    expect(screen.getByText("Reminder check-in")).toBeTruthy();
    expect(screen.getByText("Looking back")).toBeTruthy();
    expect(screen.getAllByText("Personal check-in")).toHaveLength(2);
    expect(getWatchCoverage).not.toHaveBeenCalled();
    expect(getDiarySummary).toHaveBeenCalledTimes(3);
  } finally {
    await act(async () => Dimensions.set({ window }));
  }
});

it("keeps older labels out of ratings and day counts and still links to each entry", async () => {
  const past = [
    { ...legacy, id: "past1", label_category_key: "energized", label_emotion: "Excited" },
    { ...legacy, id: "past2", label_category_key: "stressed", label_emotion: "Tense" }
  ];
  jest.mocked(getDiarySummary).mockResolvedValueOnce(summary(past));
  const screen = await render(trends());
  expect(await screen.findByText("Energized (1) · Stressed (1)")).toBeTruthy();
  expect(screen.queryByText(/Calm|average/i)).toBeNull();
  expect(screen.getByText(/Check-ins on 0 of 7 days/)).toBeTruthy();
  expect(screen.queryByText("Watch readings")).toBeNull();
  await fireEvent.press(screen.getByText("View check-ins"));
  await fireEvent.press(screen.getAllByText(/Older questions$/)[0]);
  expect(navigate).toHaveBeenCalledWith("DiaryEntry", { id: "past2" });
});

it("keeps unsynced check-ins distinct when the summary itself is offline", async () => {
  jest.mocked(usePendingCheckIns).mockReturnValue({
    ...queue,
    entries: [{ eventId: "local", observedAt: entry.observed_at, status: "pending" }]
  });
  jest.mocked(getDiarySummary).mockRejectedValueOnce(new Error("offline"));
  const screen = await render(trends());
  expect(await screen.findByText(/waiting to sync are saved on this device/)).toBeTruthy();
  expect(screen.queryByText(/Check-ins on 0|No ratings/)).toBeNull();
  expect(screen.queryByRole("image")).toBeNull();
});

it("lets a reader inspect a dot or dash and open that exact check-in without fetching again", async () => {
  const high: SummaryEntry = {
    ...entry,
    id: "high",
    observed_at: "2026-12-14T15:30:00Z",
    pleasantness: 6
  };
  const missed = {
    ...entry,
    id: "missed",
    observed_at: "2026-12-14T18:00:00Z",
    pleasantness: null
  };
  jest.mocked(getDiarySummary).mockResolvedValueOnce(summary([entry, high, missed]));
  const screen = await render(trends());
  expect(await screen.findByLabelText(/^Latest rating, .*6 of 7,/)).toBeTruthy();
  expect(screen.getByLabelText(/^Pleasantness, .*6 of 7$/)).toBeSelected();
  await fireEvent.press(screen.getByLabelText(/^Pleasantness, .*1 of 7$/));
  expect(screen.getByLabelText(/^Pleasantness, .*1 of 7$/)).toBeSelected();
  await fireEvent.press(screen.getByLabelText(/^Selected, .*1 of 7,/));
  expect(navigate).toHaveBeenCalledWith("DiaryEntry", { id: entry.id });
  await fireEvent.press(screen.getByLabelText(/^Pleasantness, .*Skipped$/));
  expect(screen.getByText("Skipped")).toBeTruthy();
  await fireEvent.press(screen.getByLabelText(/^Selected, .*Skipped$/));
  expect(navigate).toHaveBeenLastCalledWith("DiaryEntry", { id: missed.id });
  await fireEvent.press(screen.getByRole("radio", { name: /^Energy,/ }));
  expect(screen.getByLabelText(/^Latest rating, .*4 of 7, Moderate energy$/)).toBeTruthy();
  await fireEvent.press(screen.getByRole("radio", { name: /^Pleasantness,/ }));
  expect(screen.getByLabelText(/^Pleasantness, .*6 of 7$/)).toBeSelected();
  expect(getDiarySummary).toHaveBeenCalledTimes(1);
});

it("keeps the selected check-in current after an edit and falls back when it is deleted", async () => {
  const newest: SummaryEntry = {
    ...entry,
    id: "newest",
    observed_at: "2026-12-14T15:00:00Z",
    pleasantness: 7
  };
  jest
    .mocked(getDiarySummary)
    .mockResolvedValueOnce(summary([entry, newest]))
    .mockResolvedValueOnce(summary([{ ...entry, revision: 2, pleasantness: 5 }, newest]))
    .mockResolvedValueOnce(summary([newest]));
  const screen = await render(trends());
  await fireEvent.press(await screen.findByLabelText(/^Pleasantness, .*1 of 7$/));
  await fireEvent.press(screen.getByLabelText(/^Selected, .*1 of 7,/));
  expect(navigate).toHaveBeenCalledWith("DiaryEntry", { id: entry.id });
  async function returnToTrends() {
    mockFocused = false;
    await screen.rerender(trends());
    mockFocused = true;
    await screen.rerender(trends());
  }
  await returnToTrends();
  expect(await screen.findByLabelText(/^Selected, .*5 of 7,/)).toBeTruthy();
  await returnToTrends();
  expect(await screen.findByLabelText(/^Latest rating, .*7 of 7,/)).toBeTruthy();
  expect(screen.queryByLabelText(/^Selected,/)).toBeNull();
});

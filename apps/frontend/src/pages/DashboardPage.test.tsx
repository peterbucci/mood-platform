import { act, fireEvent, render, within } from "@testing-library/react-native";
import { AppState } from "react-native";

import { getDiarySummary, type SummaryEntry } from "../api/diarySummary";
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
  let first!: (rows: SummaryEntry[]) => void;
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
    .mockResolvedValueOnce([entry]);
  const screen = await render(trends());
  await fireEvent.press(screen.getByLabelText("Last 14 days"));
  expect(read.mock.calls[0][1].aborted).toBe(true);
  await fireEvent.press(screen.getByLabelText("Last 30 days"));
  expect(read.mock.calls[1][1].aborted).toBe(true);
  await fireEvent.press(screen.getByLabelText("Last 30 days"));
  expect(read.mock.calls.map(([days]) => days)).toEqual([7, 14, 30]);
  await act(async () => {
    first([]);
    fail(new Error("old range"));
  });
  expect(screen.getByText("1 synced check-in")).toBeTruthy();
  expect(screen.queryByText("Try again")).toBeNull();
});

it("refreshes edits and deletions on focus while keeping the selected range and rating", async () => {
  const read = jest
    .mocked(getDiarySummary)
    .mockResolvedValueOnce([])
    .mockResolvedValueOnce([entry])
    .mockResolvedValueOnce([{ ...entry, revision: 2, energy: 6 }])
    .mockResolvedValueOnce([]);
  const screen = await render(trends());
  await fireEvent.press(await screen.findByLabelText("Last 14 days"));
  await fireEvent.press(await screen.findByLabelText("Rating to show, Pleasantness"));
  await fireEvent.press(screen.getByRole("radio", { name: "Energy" }));
  expect(screen.getByRole("image")).toHaveAccessibleName(/4 of 7/);
  async function returnToTrends() {
    mockFocused = false;
    await screen.rerender(trends());
    mockFocused = true;
    await screen.rerender(trends());
  }
  await returnToTrends();
  expect(await screen.findByRole("image")).toHaveAccessibleName(/6 of 7/);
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

it("includes more than 100 check-ins and opens the last one without fetching snapshots", async () => {
  const many = Array.from({ length: 101 }, (_, i) => ({
    ...entry,
    id: String(i),
    pleasantness: i === 100 ? (7 as const) : (1 as const)
  }));
  const read = jest.mocked(getDiarySummary).mockResolvedValueOnce([]).mockResolvedValueOnce(many);
  const screen = await render(trends());
  await fireEvent.press(screen.getByLabelText("Last 30 days"));
  expect(await screen.findByText("101 synced check-ins")).toBeTruthy();
  expect(screen.getByRole("image")).toHaveAccessibleName(/101 check-ins/);
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.getAllByText(/1 of 7$/)).toHaveLength(20);
  for (let i = 0; i < 5; i++) await fireEvent.press(screen.getByText("Show more check-ins"));
  await fireEvent.press(screen.getByText(/7 of 7$/));
  expect(navigate).toHaveBeenCalledWith("DiaryEntry", { id: "100" });
  expect(read).toHaveBeenCalledTimes(2);
});

it("waits for the complete selected range before explaining an empty diary", async () => {
  let finish!: (records: SummaryEntry[]) => void;
  jest.mocked(getDiarySummary).mockReturnValueOnce(
    new Promise<SummaryEntry[]>((resolve) => {
      finish = resolve;
    })
  );
  const screen = await render(trends());
  expect(getDiarySummary).toHaveBeenCalledWith(7, expect.any(AbortSignal));
  expect(screen.getByText(/Loading your ratings/)).toBeTruthy();
  expect(screen.queryByText(/No ratings in the last/)).toBeNull();
  await act(async () => finish([]));
  expect(screen.getByText(/Use Check in to record how you feel/)).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
});

it("shows a waiting message for local check-ins and reloads after sync", async () => {
  jest.mocked(usePendingCheckIns).mockReturnValue({
    ...queue,
    entries: [{ eventId: "local", observedAt: entry.observed_at, status: "pending" }]
  });
  jest.mocked(getDiarySummary).mockResolvedValueOnce([]).mockResolvedValueOnce([entry]);
  const screen = await render(trends());
  expect(await screen.findByText(/once your check-ins sync/)).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
  jest.mocked(usePendingCheckIns).mockReturnValue({ ...queue, syncVersion: 1 });
  await screen.rerender(trends());
  expect(await screen.findByRole("image", { name: /1 of 7/ })).toBeTruthy();
  expect(getDiarySummary).toHaveBeenCalledTimes(2);
});

it("does not convert legacy emotions or mismatched questions into ratings", async () => {
  jest.mocked(getDiarySummary).mockResolvedValueOnce([legacy, otherVersion]);
  const screen = await render(trends());
  expect(await screen.findByText(/Older entries use different questions/)).toBeTruthy();
  expect(screen.queryByText(/Peaceful|6 of 7|Skipped/)).toBeNull();
  expect(screen.queryByRole("image")).toBeNull();
});

it("allows retrying a failed request without exposing the server error", async () => {
  jest
    .mocked(getDiarySummary)
    .mockRejectedValueOnce(new Error("Internal details"))
    .mockResolvedValueOnce([entry]);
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
  jest.mocked(getDiarySummary).mockResolvedValueOnce([
    { ...entry, id: "morning", observed_at: morning.toISOString(), pleasantness: 6 },
    { ...entry, id: "evening", observed_at: evening.toISOString(), pleasantness: 6 },
    { ...entry, id: "midnight", observed_at: midnight.toISOString(), pleasantness: 4 }
  ]);
  const screen = await render(trends());
  const chart = await screen.findByRole("image");
  expect(chart).toHaveAccessibleName(/6 of 7.*6 of 7.*4 of 7$/);
  const labels = within(chart);
  expect(labels.getByText(dateLabel(morning))).toBeTruthy();
  expect(labels.getByText(dateLabel(midnight))).toBeTruthy();
  // Scores are printed only on the vertical axis, even when they repeat.
  expect(labels.getAllByText("6")).toHaveLength(1);
  expect(labels.getAllByText("4")).toHaveLength(1);
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.getAllByText(/6 of 7$/)).toHaveLength(2);
});

it("keeps skipped answers between the correct ratings and links to each original entry", async () => {
  const skipped = {
    ...entry,
    id: "middle",
    observed_at: "2026-12-15T12:15:00Z",
    pleasantness: null
  };
  const newest: SummaryEntry = {
    ...entry,
    id: "last",
    observed_at: "2026-12-16T12:15:00Z",
    pleasantness: 7
  };
  jest
    .mocked(getDiarySummary)
    .mockResolvedValueOnce([entry, otherVersion, legacy, skipped, newest]);
  const screen = await render(trends());
  const plot = await screen.findByRole("image");
  expect(plot).toHaveAccessibleName(/1 of 7.*Skipped.*7 of 7$/);
  expect(plot).not.toHaveAccessibleName(/6 of 7|Peaceful/);
  expect(within(plot).getByText("—")).toBeTruthy();
  const missed = new Date(skipped.observed_at);
  expect(
    within(plot).getByText(
      missed.toLocaleDateString(undefined, {
        day: "numeric",
        month: "short",
        year: missed.getFullYear() === new Date().getFullYear() ? undefined : "numeric"
      })
    )
  ).toBeTruthy();
  expect(screen.queryByText(/Skipped/)).toBeNull();
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.getAllByText(/of 7$|Skipped$/)).toHaveLength(3);
  expect(screen.getAllByText(/Older questions$/)).toHaveLength(2);
  expect(screen.queryByText(/Peaceful/)).toBeNull();
  await fireEvent.press(screen.getByText(/Skipped$/));
  expect(navigate).toHaveBeenCalledWith("DiaryEntry", { id: skipped.id });
  await fireEvent.press(screen.getByText(/7 of 7$/));
  expect(navigate).toHaveBeenLastCalledWith("DiaryEntry", { id: newest.id });
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.queryByText(/Skipped$/)).toBeNull();
});

it("switches ratings, updates optional help and shows no chart for an unanswered question", async () => {
  jest.mocked(getDiarySummary).mockResolvedValueOnce([entry]);
  const screen = await render(trends());
  await fireEvent.press(await screen.findByLabelText("Rating to show, Pleasantness"));
  expect(screen.getAllByRole("radio")).toHaveLength(4);
  expect(screen.getByRole("radio", { name: "Pleasantness" })).toBeChecked();
  await fireEvent.press(screen.getByRole("radio", { name: "Energy" }));
  expect(screen.queryByRole("radio")).toBeNull();
  expect(screen.getByRole("image", { name: /4 of 7/ })).toBeTruthy();
  expect(screen.queryByText(/Moderate energy/)).toBeNull();
  await fireEvent.press(screen.getByText("About this rating"));
  expect(screen.getByText(/4 · Moderate energy/)).toBeTruthy();
  expect(screen.getByText(/Dates follow your device/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText("Rating to show, Energy"));
  await fireEvent.press(screen.getByRole("radio", { name: "Stress" }));
  expect(screen.getByText(/You skipped this question/)).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
  expect(screen.queryByText(/Moderate energy/)).toBeNull();
  expect(screen.getByText(/4 · Moderate stress/)).toBeTruthy();
  await fireEvent.press(screen.getByText("About this rating"));
  expect(screen.queryByText(/Moderate stress/)).toBeNull();
  expect(getDiarySummary).toHaveBeenCalledTimes(1);
});

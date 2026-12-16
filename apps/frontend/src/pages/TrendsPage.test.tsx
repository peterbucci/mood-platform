import { act, fireEvent, render, within } from "@testing-library/react-native";

import { apiGet } from "../api/client";
import { createApiError } from "../api/errors";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { DiaryEntry } from "../types/diary";
import { currentQuestionnaire, initialAnswers } from "../utils/questionnaire";
import TrendsPage from "./TrendsPage";

jest.mock("../api/client");
jest.mock("../hooks/usePendingCheckIns", () => ({ usePendingCheckIns: jest.fn() }));
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));

const entry: DiaryEntry = {
  ...initialAnswers(),
  id: "first",
  observed_at: "2026-12-14T12:15:00Z",
  time_zone: "UTC",
  schema_version: 1,
  questionnaire_version: currentQuestionnaire().version,
  revision: 1,
  complete: false,
  source: "personal",
  pleasantness: 1,
  energy: 4,
  label_category_key: null,
  label_emotion: null
};
const legacy: DiaryEntry = {
  ...entry,
  ...initialAnswers(),
  id: "legacy",
  schema_version: 0,
  source: "legacy",
  questionnaire_version: null,
  label_category_key: "calm",
  label_emotion: "Peaceful"
};
const otherVersion: DiaryEntry = {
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
    <TrendsPage
      route={{ key: "trends", name: "Dashboard", params: undefined }}
      navigation={{ navigate } as never}
    />
  );
}

beforeEach(() => {
  jest.resetAllMocks();
  jest.mocked(usePendingCheckIns).mockReturnValue(queue);
});

it("waits for the seven latest entries before explaining an empty diary", async () => {
  let finish!: (records: DiaryEntry[]) => void;
  jest.mocked(apiGet).mockReturnValueOnce(
    new Promise<DiaryEntry[]>((resolve) => {
      finish = resolve;
    })
  );
  const screen = await render(trends());
  expect(apiGet).toHaveBeenCalledWith("/diary?limit=7&offset=0", expect.anything());
  expect(screen.getByText(/Loading your ratings/)).toBeTruthy();
  expect(screen.queryByText("No recent ratings yet")).toBeNull();
  await act(async () => finish([]));
  expect(screen.getByText(/Use Check in to record how you feel/)).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
});

it("shows a waiting message for local check-ins and reloads after sync", async () => {
  jest.mocked(usePendingCheckIns).mockReturnValue({
    ...queue,
    entries: [{ eventId: "local", observedAt: entry.observed_at, status: "pending" }]
  });
  jest.mocked(apiGet).mockResolvedValueOnce([]).mockResolvedValueOnce([entry]);
  const screen = await render(trends());
  expect(await screen.findByText(/once your check-ins sync/)).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
  jest.mocked(usePendingCheckIns).mockReturnValue({ ...queue, syncVersion: 1 });
  await screen.rerender(trends());
  expect(await screen.findByRole("image", { name: /1 of 7/ })).toBeTruthy();
  expect(apiGet).toHaveBeenCalledTimes(2);
});

it("does not convert legacy emotions or mismatched questions into ratings", async () => {
  jest.mocked(apiGet).mockResolvedValueOnce([legacy, otherVersion]);
  const screen = await render(trends());
  expect(await screen.findByText(/Older entries use different questions/)).toBeTruthy();
  expect(screen.queryByText(/Peaceful|6 of 7|Skipped/)).toBeNull();
  expect(screen.queryByRole("image")).toBeNull();
});

it("allows retrying a failed request without exposing the server error", async () => {
  jest
    .mocked(apiGet)
    .mockRejectedValueOnce(new Error("Internal details"))
    .mockResolvedValueOnce([entry]);
  const screen = await render(trends());
  expect(await screen.findByText(/You can still check in/)).toBeTruthy();
  expect(screen.queryByText("Internal details")).toBeNull();
  await fireEvent.press(screen.getByText("Try again"));
  expect(await screen.findByText("Recent check-ins")).toBeTruthy();
  expect(apiGet).toHaveBeenCalledTimes(2);
});

it("opens diary access when the device needs verification", async () => {
  jest
    .mocked(apiGet)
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
  jest.mocked(apiGet).mockResolvedValueOnce([
    { ...entry, id: "midnight", observed_at: midnight.toISOString(), pleasantness: 4 },
    { ...entry, id: "evening", observed_at: evening.toISOString(), pleasantness: 6 },
    { ...entry, id: "morning", observed_at: morning.toISOString(), pleasantness: 6 }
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
  const newest: DiaryEntry = {
    ...entry,
    id: "last",
    observed_at: "2026-12-16T12:15:00Z",
    pleasantness: 7
  };
  jest.mocked(apiGet).mockResolvedValueOnce([newest, otherVersion, skipped, legacy, entry]);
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
  await fireEvent.press(screen.getByText(/Skipped$/));
  expect(navigate).toHaveBeenCalledWith("DiaryEntry", { id: skipped.id });
  await fireEvent.press(screen.getByText(/7 of 7$/));
  expect(navigate).toHaveBeenLastCalledWith("DiaryEntry", { id: newest.id });
  await fireEvent.press(screen.getByText("View check-ins"));
  expect(screen.queryByText(/Skipped$/)).toBeNull();
});

it("switches ratings, updates optional help and shows no chart for an unanswered question", async () => {
  jest.mocked(apiGet).mockResolvedValueOnce([entry]);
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
  expect(screen.getByText(/7 most recent synced diary entries/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText("Rating to show, Energy"));
  await fireEvent.press(screen.getByRole("radio", { name: "Stress" }));
  expect(screen.getByText(/You skipped this question/)).toBeTruthy();
  expect(screen.queryByRole("image")).toBeNull();
  expect(screen.queryByText(/Moderate energy/)).toBeNull();
  expect(screen.getByText(/4 · Moderate stress/)).toBeTruthy();
  await fireEvent.press(screen.getByText("About this rating"));
  expect(screen.queryByText(/Moderate stress/)).toBeNull();
  expect(apiGet).toHaveBeenCalledTimes(1);
});

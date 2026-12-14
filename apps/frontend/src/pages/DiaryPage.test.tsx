import { fireEvent, render, waitFor } from "@testing-library/react-native";

import { apiDelete, apiGet, apiPatch } from "../api/client";
import { createApiError } from "../api/errors";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { DiaryEntry } from "../types/diary";
import { initialAnswers } from "../utils/questionnaire";
import DiaryPage from "./DiaryPage";
import DiaryEntryPage from "./DiaryEntryPage";

jest.mock("../api/client");
jest.mock("../hooks/usePendingCheckIns", () => ({ usePendingCheckIns: jest.fn() }));
jest.mock("expo-crypto", () => ({ randomUUID: jest.fn() }));
jest.mock("@react-navigation/native", () => ({
  useFocusEffect: (effect: () => void) => require("react").useEffect(effect, [effect])
}));

const entry: DiaryEntry = {
  ...initialAnswers(),
  id: "1e095538-e928-470e-84b7-8e8722f08025",
  observed_at: "2026-05-03T12:15:00Z",
  time_zone: "America/New_York",
  schema_version: 1,
  questionnaire_version: "v1",
  revision: 1,
  complete: false,
  source: "personal",
  pleasantness: 6,
  label_category_key: null,
  label_emotion: null
};
const route = { key: "detail", name: "DiaryEntry" as const, params: { id: entry.id } };
const local = { eventId: "local-event", observedAt: entry.observed_at, status: "pending" as const };
const queue = {
  enqueue: undefined,
  accessChanged: jest.fn(),
  entries: [],
  syncVersion: 0,
  storageError: false,
  retryEntry: jest.fn(),
  deleteEntry: jest.fn()
};

function diary(navigation = { navigate: jest.fn() }) {
  return (
    <DiaryPage
      route={{ key: "list", name: "Diary", params: undefined }}
      navigation={navigation as never}
    />
  );
}

beforeEach(() => {
  jest.resetAllMocks();
  jest.mocked(usePendingCheckIns).mockReturnValue(queue);
});

it("guides a new device to enrollment without reporting an empty diary", async () => {
  const navigation = { navigate: jest.fn() };
  jest
    .mocked(apiGet)
    .mockRejectedValueOnce(createApiError({ message: "Key required", status: 401 }));
  const screen = await render(diary(navigation));
  await fireEvent.press(await screen.findByText("Open Settings"));
  expect(navigation.navigate).toHaveBeenCalledWith("Settings");
  expect(screen.queryByText("Use Check in to start your diary.")).toBeNull();
});

it("preserves legacy labels separately from ratings and opens an individual entry", async () => {
  const navigation = { navigate: jest.fn() };
  jest.mocked(apiGet).mockResolvedValueOnce([
    entry,
    {
      ...entry,
      id: "old",
      schema_version: 0,
      pleasantness: null,
      label_category_key: "calm",
      label_emotion: "Peaceful"
    }
  ]);
  const screen = await render(diary(navigation));
  expect(await screen.findByText("Legacy entry")).toBeTruthy();
  expect(screen.getByText("Sent · Partial")).toBeTruthy();
  expect(screen.getByText("calm · Peaceful")).toBeTruthy();
  await fireEvent.press(screen.getByText("Pleasantness 6"));
  expect(navigation.navigate).toHaveBeenCalledWith("DiaryEntry", { id: entry.id });
});

it("shows a saved check-in offline and confirms local deletion without deleting a sent entry", async () => {
  jest.mocked(apiGet).mockRejectedValueOnce(new Error("Offline"));
  jest.mocked(usePendingCheckIns).mockReturnValue({ ...queue, entries: [local] });
  const screen = await render(diary());
  expect(await screen.findByText("Could not load sent entries.")).toBeTruthy();
  expect(screen.getByText(/Pending · Saved on this device/)).toBeTruthy();
  expect(screen.getByText(new Date(local.observedAt).toLocaleString())).toBeTruthy();
  expect(screen.queryByText(local.eventId)).toBeNull();
  await fireEvent.press(screen.getByText("Delete"));
  await fireEvent.press(screen.getByText("Keep"));
  expect(queue.deleteEntry).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText("Delete"));
  expect(screen.getByText(/Any entry already sent stays in your diary/)).toBeTruthy();
  await fireEvent.press(screen.getByText("Delete copy"));
  expect(queue.deleteEntry).toHaveBeenCalledWith(local.eventId);
  expect(apiDelete).not.toHaveBeenCalled();
});

it("retries the same event and refreshes sent history after a successful sync", async () => {
  jest
    .mocked(apiGet)
    .mockResolvedValueOnce([])
    .mockResolvedValueOnce([{ ...entry, complete: true }]);
  jest
    .mocked(usePendingCheckIns)
    .mockReturnValue({ ...queue, entries: [{ ...local, status: "retry" }] });
  const screen = await render(diary());
  expect(await screen.findByText(/Retry needed/)).toBeTruthy();
  expect(screen.queryByText("Use Check in to start your diary.")).toBeNull();
  await fireEvent.press(screen.getByText("Retry sync"));
  expect(queue.retryEntry).toHaveBeenCalledWith(local.eventId);
  jest
    .mocked(usePendingCheckIns)
    .mockReturnValue({ ...queue, entries: [{ ...local, status: "sending" }] });
  await screen.rerender(diary());
  expect(screen.getByText(/Sending/)).toBeTruthy();
  expect(screen.queryByText("Retry sync")).toBeNull();
  expect(apiGet).toHaveBeenCalledTimes(1);
  jest.mocked(usePendingCheckIns).mockReturnValue({ ...queue, syncVersion: 1 });
  await screen.rerender(diary());
  expect(await screen.findByText("Sent · Complete")).toBeTruthy();
  expect(apiGet).toHaveBeenCalledTimes(2);
});

it("shows a single sent row after a lost response", async () => {
  jest.mocked(apiGet).mockResolvedValueOnce([{ ...entry, client_event_id: local.eventId }]);
  jest.mocked(usePendingCheckIns).mockReturnValue({ ...queue, entries: [local] });
  const screen = await render(diary());
  expect(await screen.findByText("Sent · Partial")).toBeTruthy();
  expect(screen.getAllByText(new Date(local.observedAt).toLocaleString())).toHaveLength(1);
  expect(screen.queryByText("Retry sync")).toBeNull();
  jest.mocked(usePendingCheckIns).mockReturnValue({
    ...queue,
    entries: [{ ...local, status: "conflict" }]
  });
  await screen.rerender(diary());
  expect(screen.getByText("Delete")).toBeTruthy();
});

it("gives specific recovery options without displaying server or device error details", async () => {
  const navigation = { navigate: jest.fn() };
  jest.mocked(apiGet).mockResolvedValueOnce([]);
  jest.mocked(usePendingCheckIns).mockReturnValue({
    ...queue,
    entries: [
      { ...local, status: "validation" },
      { ...local, eventId: "other", status: "access" },
      { ...local, eventId: "conflict", status: "conflict" }
    ]
  });
  queue.retryEntry.mockRejectedValueOnce(new Error("Internal details"));
  const screen = await render(diary(navigation));
  expect(await screen.findByText(/server rejected/)).toBeTruthy();
  expect(screen.getByText(/entry or prompt has changed/)).toBeTruthy();
  await fireEvent.press(screen.getByText("Open Settings"));
  expect(navigation.navigate).toHaveBeenCalledWith("Settings");
  await fireEvent.press(screen.getByText("Retry sync"));
  expect(screen.getByText(/Could not update this copy/)).toBeTruthy();
  expect(screen.queryByText("Internal details")).toBeNull();
});

it("avoids an empty diary message when secure storage is unavailable", async () => {
  jest.mocked(apiGet).mockResolvedValueOnce([]);
  jest.mocked(usePendingCheckIns).mockReturnValue({ ...queue, storageError: true });
  const screen = await render(diary());
  expect(await screen.findByText(/Could not access pending check-ins/)).toBeTruthy();
  expect(screen.queryByText("Use Check in to start your diary.")).toBeNull();
});

it("sends only mutable fields and the revision when correcting an entry", async () => {
  jest.mocked(apiGet).mockResolvedValueOnce(entry);
  jest.mocked(apiPatch).mockResolvedValueOnce({ ...entry, stress: 7, revision: 2 });
  const screen = await render(<DiaryEntryPage route={route} navigation={{} as never} />);
  await fireEvent.press(await screen.findByText("Correct entry"));
  await fireEvent.press(screen.getByLabelText("Stress, 7 of 7, Extremely stressed"));
  await fireEvent.press(screen.getByText("Save correction"));
  expect(apiPatch).toHaveBeenCalledWith(
    `/diary/${entry.id}`,
    {
      ...initialAnswers(entry),
      stress: 7,
      expected_revision: 1
    },
    expect.anything()
  );
  expect(await screen.findByText(/Revision 2/)).toBeTruthy();
});

it("returns to diary history from the entry without deleting it", async () => {
  const navigation = { popTo: jest.fn() };
  jest.mocked(apiGet).mockResolvedValueOnce(entry);
  const screen = await render(<DiaryEntryPage route={route} navigation={navigation as never} />);
  await fireEvent.press(await screen.findByText("View diary"));
  expect(navigation.popTo).toHaveBeenCalledWith("Diary");
  expect(apiDelete).not.toHaveBeenCalled();
});

it("requires confirmation before deleting and returns to history", async () => {
  const navigation = { popTo: jest.fn() };
  jest.mocked(apiGet).mockResolvedValueOnce(entry);
  jest.mocked(apiDelete).mockResolvedValueOnce(undefined);
  const screen = await render(<DiaryEntryPage route={route} navigation={navigation as never} />);
  await fireEvent.press(await screen.findByText("Delete entry"));
  expect(apiDelete).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText("Delete permanently"));
  await waitFor(() => expect(navigation.popTo).toHaveBeenCalledWith("Diary"));
  expect(apiDelete).toHaveBeenCalledWith(`/diary/${entry.id}`, expect.anything());
});

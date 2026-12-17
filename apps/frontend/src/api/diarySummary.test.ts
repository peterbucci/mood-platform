import { apiGet } from "./client";
import { getDiarySummary, type SummaryEntry } from "./diarySummary";
import { createApiError } from "./errors";

jest.mock("./client", () => ({ apiGet: jest.fn() }));

const get = jest.mocked(apiGet);
const signal = new AbortController().signal;
const zone = "America/New_York";
const DateFormatter = Intl.DateTimeFormat;
const period = { start_date: "2026-03-03", end_date: "2026-03-09", time_zone: zone };
const entry: SummaryEntry = {
  id: "current",
  observed_at: "2026-03-10T03:59:59.999999Z",
  local_date: "2026-03-09",
  schema_version: 1,
  revision: 3,
  questionnaire_version: "v1",
  source: "personal",
  pleasantness: null,
  activation: 7,
  energy: 1,
  stress: 4,
  label_category_key: null,
  label_emotion: null
};
const legacy: SummaryEntry = {
  ...entry,
  id: "legacy",
  observed_at: "2026-03-03T05:00:00+00:00",
  local_date: "2026-03-03",
  schema_version: 0,
  revision: 1,
  questionnaire_version: null,
  source: "legacy",
  activation: null,
  energy: null,
  stress: null,
  label_category_key: "calm",
  label_emotion: "Peaceful"
};

beforeEach(() => {
  jest.useFakeTimers().setSystemTime(new Date("2026-03-10T03:59:59.999Z"));
  jest
    .spyOn(Intl, "DateTimeFormat")
    .mockImplementation(
      (locales, options) => new DateFormatter(locales, { timeZone: zone, ...options })
    );
  get.mockReset();
});

afterEach(() => {
  jest.restoreAllMocks();
  jest.useRealTimers();
});

it("requests device dates across DST and preserves all rows and partial answers in order", async () => {
  const rows = [
    legacy,
    ...Array.from({ length: 120 }, (_, i) => ({
      ...entry,
      id: String(i).padStart(3, "0"),
      observed_at: `2026-03-09T12:00:00.${String(i).padStart(6, "0")}Z`,
      questionnaire_version: "v2"
    })),
    entry
  ];
  get.mockResolvedValue({ ...period, rows: rows.map((row) => ({ ...row, note: "private" })) });
  expect(await getDiarySummary(7, signal)).toEqual(rows);
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(
    "/diary/summary?end_date=2026-03-09&days=7&time_zone=America%2FNew_York",
    { signal }
  );
});

it("recomputes the local range and zone on each read and accepts a valid empty result", async () => {
  jest.setSystemTime(new Date("2026-11-02T05:10:00Z"));
  get.mockResolvedValueOnce({
    ...period,
    start_date: "2026-10-20",
    end_date: "2026-11-02",
    rows: []
  });
  expect(await getDiarySummary(14, signal)).toEqual([]);
  expect(get).toHaveBeenLastCalledWith(
    "/diary/summary?end_date=2026-11-02&days=14&time_zone=America%2FNew_York",
    { signal }
  );
  jest.setSystemTime(new Date("2026-12-31T16:01:00Z"));
  jest
    .mocked(Intl.DateTimeFormat)
    .mockImplementation(
      (locales, options) => new DateFormatter(locales, { timeZone: "Asia/Taipei", ...options })
    );
  get.mockResolvedValueOnce({
    start_date: "2026-12-03",
    end_date: "2027-01-01",
    time_zone: "Asia/Taipei",
    rows: []
  });
  expect(await getDiarySummary(30, signal)).toEqual([]);
  expect(get).toHaveBeenLastCalledWith(
    "/diary/summary?end_date=2027-01-01&days=30&time_zone=Asia%2FTaipei",
    { signal }
  );
});

it.each([
  null,
  { ...period, rows: null },
  { ...period, start_date: "2026-03-02", rows: [] },
  { ...period, time_zone: "UTC", rows: [] },
  { ...period, rows: [entry, entry] },
  {
    ...period,
    rows: [entry, { ...entry, id: "older", observed_at: "2026-03-10T03:59:59.999998Z" }]
  },
  { ...period, rows: [{ ...entry, observed_at: "2026-03-10T04:00:00Z" }] },
  { ...period, rows: [{ ...entry, observed_at: "private" }] },
  { ...period, rows: [{ ...entry, stress: 0 }] },
  { ...period, rows: [{ ...entry, energy: 4.1 }] },
  { ...period, rows: [{ ...entry, questionnaire_version: null }] },
  { ...period, rows: [{ ...legacy, stress: 4 }] }
])("rejects an inconsistent response without displaying its contents (%#)", async (payload) => {
  get.mockResolvedValue(payload);
  await expect(getDiarySummary(7, signal)).rejects.toThrow("Invalid diary summary.");
});

it("preserves authentication failures for diary access recovery", async () => {
  const error = createApiError({ status: 401, message: "Verify access" });
  get.mockRejectedValue(error);
  await expect(getDiarySummary(7, signal)).rejects.toBe(error);
});

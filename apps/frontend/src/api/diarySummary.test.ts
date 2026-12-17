import { apiGet } from "./client";
import { getDiarySummary, getWatchCoverage, type SummaryEntry } from "./diarySummary";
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
  expect(await getDiarySummary(7, signal)).toEqual({ ...period, rows });
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(
    "/diary/summary?end_date=2026-03-09&days=7&time_zone=America%2FNew_York",
    { signal }
  );
});

it("recomputes the local range and zone on each read and accepts a valid empty result", async () => {
  jest.setSystemTime(new Date("2026-11-02T05:10:00Z"));
  const november = {
    ...period,
    start_date: "2026-10-20",
    end_date: "2026-11-02",
    rows: []
  };
  get.mockResolvedValueOnce(november);
  expect(await getDiarySummary(14, signal)).toEqual(november);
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
  const newYear = {
    start_date: "2026-12-03",
    end_date: "2027-01-01",
    time_zone: "Asia/Taipei",
    rows: []
  };
  get.mockResolvedValueOnce(newYear);
  expect(await getDiarySummary(30, signal)).toEqual(newYear);
  expect(get).toHaveBeenLastCalledWith(
    "/diary/summary?end_date=2027-01-01&days=30&time_zone=Asia%2FTaipei",
    { signal }
  );
});

it.each([
  null,
  { ...period, rows: null },
  { ...period, start_date: "2026-03-02", rows: [] },
  { ...period, end_date: "2026-03-10", rows: [] },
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
  await expect(getWatchCoverage(period, 7, signal)).rejects.toBe(error);
});

const coverage = { ...period, total: 3, pending: 1, steps: 2, heart_rate: 2, sleep: 0 };

it("loads only watch counts on demand for the original period even after midnight", async () => {
  get.mockResolvedValueOnce({ ...period, rows: [entry] });
  const summary = await getDiarySummary(7, signal);
  expect(get).toHaveBeenCalledTimes(1);
  jest.setSystemTime(new Date("2026-03-10T04:00:00Z"));
  jest
    .mocked(Intl.DateTimeFormat)
    .mockImplementation(
      (locales, options) => new DateFormatter(locales, { timeZone: "Asia/Taipei", ...options })
    );
  get.mockResolvedValueOnce({ ...coverage, signals: {}, rows: [entry] });
  expect(await getWatchCoverage(summary, 7, signal)).toEqual(coverage);
  expect(get).toHaveBeenLastCalledWith(
    "/diary/watch-coverage?end_date=2026-03-09&days=7&time_zone=America%2FNew_York",
    { signal }
  );
});

it("accepts a period with no eligible check-ins and rejects mismatched day selections", async () => {
  const empty = { ...period, total: 0, pending: 0, steps: 0, heart_rate: 0, sleep: 0 };
  get.mockResolvedValueOnce(empty);
  expect(await getWatchCoverage(period, 7, signal)).toEqual(empty);
  await expect(getWatchCoverage(period, 14, signal)).rejects.toThrow("Invalid diary summary.");
  expect(get).toHaveBeenCalledTimes(1);
});

it.each([
  null,
  { ...coverage, start_date: "2026-03-02" },
  { ...coverage, end_date: "2026-03-10" },
  { ...coverage, time_zone: "UTC" },
  { ...coverage, total: Number.MAX_SAFE_INTEGER + 1 },
  { ...coverage, total: "3" },
  { ...coverage, pending: 4 },
  { ...coverage, pending: -1 },
  { ...coverage, steps: 3 },
  { ...coverage, heart_rate: 1.5 },
  { ...coverage, sleep: null }
])("rejects watch counts from another period or outside valid bounds (%#)", async (payload) => {
  get.mockResolvedValue(payload);
  await expect(getWatchCoverage(period, 7, signal)).rejects.toThrow("Invalid diary summary.");
});

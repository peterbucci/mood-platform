import { diaryCoverage } from "./dashboardAnalytics";

it.each([
  ["2026-03-05", "2026-03-11", "Mar 5–11"],
  ["2026-10-29", "2026-11-04", "Oct 29–Nov 4"],
  ["2026-12-30", "2027-01-05", "Dec 30, 2026–Jan 5, 2027"],
  ["2028-02-26", "2028-03-03", "Feb 26–Mar 3"]
])("shows each local day once from %s through %s", (start_date, end_date, period) => {
  const coverage = diaryCoverage({ start_date, end_date, time_zone: "America/New_York", rows: [] });
  expect(coverage.period).toBe(period);
  expect(coverage.activeDays).toBe(0);
  for (const { count, days } of coverage.questions) {
    expect(count).toBe(0);
    expect(days).toHaveLength(7);
    expect(new Set(days.map((day) => day.date)).size).toBe(7);
    expect(days[0].date).toBe(start_date);
    expect(days[6].date).toBe(end_date);
    expect(days.every((day) => day.status === "empty")).toBe(true);
  }
});

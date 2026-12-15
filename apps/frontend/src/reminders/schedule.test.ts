import {
  defaultPreferences,
  planReminders,
  validatePreferences,
  type Preferences
} from "./schedule";

const start = new Date("2026-12-14T00:00:00Z");
const ny = "America/New_York";

function enabled(): Preferences {
  return { ...defaultPreferences("synthetic study seed"), enabled: true };
}

function oneWindow(from: string, to: string) {
  const p = enabled();
  p.windows[0] = { enabled: true, start: from, end: to };
  p.windows[1].enabled = p.windows[2].enabled = false;
  p.quietStart = "22:00";
  p.quietEnd = "00:00";
  return p;
}

it("starts opted out and never schedules disabled windows", () => {
  const p = defaultPreferences("seed");
  expect(validatePreferences(p)).toBeNull();
  expect(planReminders(p, start, "UTC", 14)).toEqual([]);
  p.enabled = true;
  p.windows[1].enabled = false;
  expect(planReminders(p, start, "UTC", 2).map((slot) => slot.window)).toEqual([1, 3, 1, 3]);
  p.windows.forEach((w) => {
    w.enabled = false;
  });
  expect(validatePreferences(p)).toMatch(/at least one/i);
  expect(planReminders(p, start, "UTC", 2)).toEqual([]);
});

it.each(["8:00", "08:60", "24:00", "09:00 ", "08:00:00", "-1:00"])(
  "rejects malformed local time %s",
  (startTime) => {
    const p = oneWindow(startTime, "11:00");
    expect(validatePreferences(p)).toMatch(/HH:mm/);
    expect(planReminders(p, start, "UTC", 1)).toEqual([]);
  }
);

it("accepts adjacent half-open windows and rejects overlapping or reversed intervals", () => {
  const p = enabled();
  p.windows[0].end = p.windows[1].start;
  expect(validatePreferences(p)).toBeNull();
  p.windows[1].start = "11:59";
  expect(validatePreferences(p)).toMatch(/overlap/);
  expect(validatePreferences(oneWindow("11:00", "11:00"))).toMatch(/same day/);
  expect(validatePreferences(oneWindow("21:00", "02:00"))).toMatch(/same day/);
  p.quietStart = p.quietEnd;
  expect(validatePreferences(p)).toMatch(/quiet/);
});

it("excludes daytime and overnight quiet hours including the exact start", () => {
  const p = oneWindow("06:30", "07:01");
  p.quietEnd = "07:00";
  expect(planReminders(p, start, "UTC", 1)[0].scheduled_at).toBe("2026-12-14T07:00:00.000Z");
  p.quietStart = "06:31";
  expect(
    planReminders(p, start, "UTC", 14).every((s) =>
      ["06:30", "07:00"].includes(s.scheduled_at.slice(11, 16))
    )
  ).toBe(true);
  p.quietStart = "06:30";
  p.quietEnd = "07:01";
  expect(validatePreferences(p)).toMatch(/quiet/);
  expect(planReminders(p, start, "UTC", 1)).toEqual([]);
});

it("draws independently for each window and date, without replacements after a restart", () => {
  const p = enabled();
  const draws = planReminders(p, start, "UTC", 14);
  expect(draws).toHaveLength(42);
  expect(new Set(draws.map((d) => d.day + "/" + d.window)).size).toBe(42);
  for (const slot of draws) {
    const w = p.windows[slot.window - 1];
    const time = slot.scheduled_at.slice(11, 16);
    expect(w.start <= time && time < w.end).toBe(true);
    expect(slot.scheduled_at.endsWith(":00.000Z")).toBe(true);
  }
  expect(new Set(draws.map((d) => d.scheduled_at.slice(11, 16))).size).toBeGreaterThan(20);
  expect(planReminders({ ...p, seed: "different" }, start, "UTC", 14)).not.toEqual(draws);
  const restarted = new Date(draws[0].scheduled_at);
  expect(planReminders(JSON.parse(JSON.stringify(p)), restarted, "UTC", 14)).toEqual(
    draws.slice(1)
  );
  p.windows[1].enabled = false;
  expect(planReminders(p, start, "UTC", 14)).toEqual(draws.filter((d) => d.window !== 2));
});

it("uses the current local date and converts the same local window after travel", () => {
  const p = oneWindow("08:30", "08:31");
  const now = new Date("2026-12-14T23:00:00Z");
  expect(planReminders(p, now, ny, 1)).toEqual([]);
  const taipei = planReminders(p, now, "Asia/Taipei", 1);
  expect(taipei).toEqual([
    {
      day: "2026-12-15",
      window: 1,
      scheduled_at: "2026-12-15T00:30:00.000Z",
      time_zone: "Asia/Taipei"
    }
  ]);
  expect(planReminders(p, now, ny, 2)[0].scheduled_at).toBe("2026-12-15T13:30:00.000Z");
});

it("preserves the same seeded local draws when re-planning in another zone", () => {
  const p = enabled();
  const draws = (zone: string, now: Date) =>
    planReminders(p, now, zone, 1).map((slot) => slot.scheduled_at);
  expect(draws("UTC", start)).toEqual([
    "2026-12-14T09:21:00.000Z",
    "2026-12-14T13:04:00.000Z",
    "2026-12-14T19:03:00.000Z"
  ]);
  expect(draws("Asia/Taipei", new Date("2026-12-13T16:00:00Z"))).toEqual([
    "2026-12-14T01:21:00.000Z",
    "2026-12-14T05:04:00.000Z",
    "2026-12-14T11:03:00.000Z"
  ]);
});

it("skips missing minutes on a spring-forward date and preserves the next local day", () => {
  const now = new Date("2026-03-07T05:00:00Z");
  const p = oneWindow("02:00", "03:00");
  expect(planReminders(p, now, ny, 3).map((s) => s.scheduled_at)).toEqual([
    expect.stringMatching(/^2026-03-07T07:/),
    expect.stringMatching(/^2026-03-09T06:/)
  ]);
  const partial = oneWindow("02:30", "03:01");
  expect(planReminders(partial, new Date("2026-03-08T05:00:00Z"), ny, 1)[0].scheduled_at).toBe(
    "2026-03-08T07:00:00.000Z"
  );
});

it("chooses the first occurrence of a folded minute and never replaces it on restart", () => {
  const p = oneWindow("01:30", "01:31");
  const now = new Date("2026-11-01T04:00:00Z");
  expect(planReminders(p, now, ny, 2).map((s) => s.scheduled_at)).toEqual([
    "2026-11-01T05:30:00.000Z",
    "2026-11-02T06:30:00.000Z"
  ]);
  expect(planReminders(p, new Date("2026-11-01T06:00:00Z"), ny, 1)).toEqual([]);
});

it("handles a 30-minute spring gap without assuming a one-hour transition", () => {
  const p = oneWindow("02:00", "02:31");
  const now = new Date("2026-10-03T14:00:00Z");
  expect(planReminders(p, now, "Australia/Lord_Howe", 1)[0].scheduled_at).toBe(
    "2026-10-03T15:30:00.000Z"
  );
});

it("bounds timezone conversions by days rather than minutes in the study windows", () => {
  const calls = jest.spyOn(Intl.DateTimeFormat.prototype, "formatToParts");
  try {
    expect(planReminders(enabled(), new Date("2026-03-01T05:00:00Z"), ny, 56)).toHaveLength(168);
    expect(calls.mock.calls.length).toBeLessThan(150);
  } finally {
    calls.mockRestore();
  }
});

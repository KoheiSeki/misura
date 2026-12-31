import { describe, expect, it } from "vitest";

import {
  formatDateKey,
  formatJstDateWithWeekday,
  formatJstDueLabel,
  formatJstDueWithWeekday,
} from "@/lib/date-time";

// 2026-11-10 15:00 JST
const NOW = new Date("2026-11-10T06:00:00Z");

describe("formatJstDueLabel", () => {
  it.each([
    ["2026-11-10T00:30:00Z", "09:30"],
    ["2026-11-09T00:00:00Z", "昨日 09:00"],
    ["2026-11-11T00:00:00Z", "明日 09:00"],
    ["2026-11-07T00:00:00Z", "11/07 09:00"],
    // UTC では 11/10 だが JST では 11/11 0:00
    ["2026-11-10T15:00:00Z", "明日 00:00"],
  ])("formats %s as %s", (timestamp, expected) => {
    expect(formatJstDueLabel(timestamp, NOW)).toBe(expected);
  });

  it("rejects an invalid timestamp", () => {
    expect(() => formatJstDueLabel("not-a-date", NOW)).toThrow(RangeError);
  });
});

describe("formatJstDateWithWeekday", () => {
  it.each([
    ["2026-12-09T03:00:00Z", "12月9日 水曜日"],
    // UTC では 12/09 だが、JST では 12/10 0:00 を過ぎている
    ["2026-12-09T15:00:00Z", "12月10日 木曜日"],
    // UTC では 12/10 だが、JST ではまだ 12/09 の 23:59
    ["2026-12-09T14:59:00Z", "12月9日 水曜日"],
  ])("formats %s as %s", (timestamp, expected) => {
    expect(formatJstDateWithWeekday(new Date(timestamp))).toBe(expected);
  });
});

describe("formatDateKey", () => {
  it.each([
    ["2026-12-01", "12月1日"],
    ["2027-01-31", "1月31日"],
  ])("formats %s as %s", (dateKey, expected) => {
    expect(formatDateKey(dateKey)).toBe(expected);
  });
});

describe("formatJstDueWithWeekday", () => {
  it.each([
    ["2026-11-13T01:00:00Z", "11月13日 金曜日 10:00"],
    // UTC では 11/12 だが、JST では 11/13 0:00
    ["2026-11-12T15:00:00Z", "11月13日 金曜日 00:00"],
  ])("formats %s as %s", (timestamp, expected) => {
    expect(formatJstDueWithWeekday(timestamp)).toBe(expected);
  });

  it("rejects an invalid timestamp", () => {
    expect(() => formatJstDueWithWeekday("not-a-date")).toThrow(RangeError);
  });
});

import { describe, expect, it } from "vitest";

import { scenarioSummary } from "@/features/capture/scenario-summary";

describe("scenarioSummary", () => {
  it("keeps a title when there is no amount or reminder", () => {
    expect(
      scenarioSummary({
        route: "shopping",
        status: "proposed",
        title: "牛乳",
        policyVersion: "capture-scenario-v1",
      }),
    ).toBe("牛乳");
  });

  it("appends a localized yen amount", () => {
    expect(
      scenarioSummary({
        route: "expense",
        status: "proposed",
        title: "ランチ",
        amount: 1200,
        policyVersion: "capture-scenario-v1",
      }),
    ).toBe("ランチ 1,200円");
  });

  it("appends the due date with the weekday", () => {
    expect(
      scenarioSummary({
        route: "reminder",
        status: "proposed",
        title: "金曜の10時に歯医者",
        policyVersion: "capture-scenario-v1",
        dueAt: "2026-11-13T01:00:00Z",
      }),
    ).toBe("金曜の10時に歯医者 11月13日 金曜日 10:00");
  });
});

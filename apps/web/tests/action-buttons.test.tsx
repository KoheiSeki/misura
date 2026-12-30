// @vitest-environment jsdom

import type { CaptureResponse } from "@misura/api-client";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const actions = vi.hoisted(() => ({
  acceptCaptureScenarioAction: vi.fn(),
  deleteCaptureAction: vi.fn(),
  getCaptureAction: vi.fn(),
  listCaptureMessagesAction: vi.fn(),
  listCapturesAction: vi.fn(),
  replyToCaptureAction: vi.fn(),
  retryCaptureAction: vi.fn(),
  unmarkScenarioDoneAction: vi.fn(),
  updateCaptureAction: vi.fn(),
}));

vi.mock("@/features/capture/actions", () => actions);

import { CaptureDetailEditor } from "@/features/capture/capture-detail-editor";
import { CaptureListPager } from "@/features/capture/capture-list-pager";

const scenario: NonNullable<CaptureResponse["scenario"]> = {
  route: "shopping",
  status: "proposed",
  title: "牛乳",
  policyVersion: "capture-scenario-v1",
  dueAt: null,
  doneAt: null,
};

function capture(
  id: string,
  rawText: string,
  overrides: Partial<CaptureResponse> = {},
): CaptureResponse {
  return {
    id,
    rawText,
    status: "completed",
    createdAt: "2026-12-28T00:23:00Z",
    updatedAt: "2026-12-28T00:23:00Z",
    ...overrides,
  };
}

function renderEditor(initialScenario: CaptureResponse["scenario"]) {
  render(
    <CaptureDetailEditor
      captureId="capture-1"
      defaultValue="牛乳"
      initialStatus="completed"
      timeLabel="12月28日 00:23"
      initialScenario={initialScenario}
    />,
  );
}

function renderPager() {
  render(
    <CaptureListPager
      initialItems={[
        {
          id: "capture-1",
          href: "/captures/capture-1",
          rawText: "牛乳",
          status: "completed",
          timeLabel: "18:00",
          dateTime: "2026-12-28T00:23:00Z",
        },
      ]}
      initialNextCursor="cursor-1"
      initialHasNextPage
    />,
  );
}

async function click(name: string) {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
  });
}

describe("action buttons", () => {
  beforeEach(() => vi.resetAllMocks());
  afterEach(cleanup);

  it("shows the accepted scenario", async () => {
    actions.acceptCaptureScenarioAction.mockResolvedValue({
      status: "success",
      data: capture("capture-1", "牛乳", {
        scenario: { ...scenario, status: "accepted" },
      }),
    });
    renderEditor(scenario);

    await click("追加する");

    expect(actions.acceptCaptureScenarioAction.mock.calls).toEqual([
      ["capture-1"],
    ]);
    expect(screen.getByText("追加しました")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "追加する" })).toBeNull();
  });

  it("shows the scenario as open again", async () => {
    actions.unmarkScenarioDoneAction.mockResolvedValue({
      status: "success",
      data: capture("capture-1", "牛乳", { scenario }),
    });
    renderEditor({ ...scenario, doneAt: "2026-12-28T00:41:00Z" });

    await click("取り消す");

    expect(actions.unmarkScenarioDoneAction.mock.calls).toEqual([
      ["capture-1"],
    ]);
    expect(screen.queryByText("完了")).toBeNull();
  });

  it("deletes the capture only after the confirmation", async () => {
    actions.deleteCaptureAction.mockResolvedValue({ status: "idle" });
    renderEditor(null);

    await click("削除");
    expect(actions.deleteCaptureAction).not.toHaveBeenCalled();
    await click("削除");

    expect(actions.deleteCaptureAction.mock.calls).toEqual([["capture-1"]]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("disables the button while the action runs and removes the old failure", async () => {
    actions.acceptCaptureScenarioAction.mockResolvedValueOnce({
      status: "error",
      message: "追加できませんでした。",
    });
    let finish: (value: unknown) => void = () => undefined;
    actions.acceptCaptureScenarioAction.mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    renderEditor(scenario);
    await click("追加する");
    expect(screen.getByText("追加できませんでした。")).toBeTruthy();

    await click("追加する");

    expect(screen.queryByText("追加できませんでした。")).toBeNull();
    const button = screen.getByRole("button", { name: "追加しています" });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    await act(async () => finish({ status: "idle" }));
  });

  it("adds the next pages without repeating a capture, until the last one", async () => {
    actions.listCapturesAction
      .mockResolvedValueOnce({
        status: "success",
        data: {
          data: [capture("capture-1", "牛乳"), capture("capture-2", "卵")],
          meta: { nextCursor: "cursor-2", hasNextPage: true },
        },
      })
      .mockResolvedValueOnce({
        status: "success",
        data: {
          data: [capture("capture-3", "パン")],
          meta: { nextCursor: null, hasNextPage: false },
        },
      });
    renderPager();

    await click("さらに表示");
    await click("さらに表示");

    expect(actions.listCapturesAction.mock.calls).toEqual([
      ["cursor-1"],
      ["cursor-2"],
    ]);
    expect(screen.getAllByText("牛乳")).toHaveLength(1);
    expect(screen.getByText("卵")).toBeTruthy();
    expect(screen.getByText("パン")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "さらに表示" })).toBeNull();
  });
});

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
  createCaptureAction: vi.fn(),
  deleteCaptureAction: vi.fn(),
  getCaptureAction: vi.fn(),
  listCaptureMessagesAction: vi.fn(),
  listCapturesAction: vi.fn(),
  markScenarioDoneAction: vi.fn(),
  replyToCaptureAction: vi.fn(),
  retryCaptureAction: vi.fn(),
  unmarkScenarioDoneAction: vi.fn(),
  updateCaptureAction: vi.fn(),
}));
const digestActions = vi.hoisted(() => ({
  getLatestDigestReportAction: vi.fn(),
  retryDigestReportAction: vi.fn(),
}));

vi.mock("@/features/capture/actions", () => actions);
vi.mock("@/features/digest/actions", () => digestActions);

import { CaptureComposer } from "@/features/capture/capture-composer";
import { CaptureDetailEditor } from "@/features/capture/capture-detail-editor";
import { CaptureListPager } from "@/features/capture/capture-list-pager";
import { TodayList } from "@/features/capture/today-list";
import { DigestReportCard } from "@/features/digest/digest-report-card";

const NETWORK_MESSAGE =
  "通信に失敗しました。接続を確認して、もう一度お試しください";

const scenario: NonNullable<CaptureResponse["scenario"]> = {
  route: "shopping",
  status: "proposed",
  title: "牛乳",
  policyVersion: "capture-scenario-v1",
  dueAt: null,
  doneAt: null,
};

function renderEditor(
  overrides: Partial<Parameters<typeof CaptureDetailEditor>[0]> = {},
) {
  render(
    <CaptureDetailEditor
      captureId="capture-1"
      defaultValue="牛乳"
      initialStatus="completed"
      timeLabel="12月28日 00:23"
      {...overrides}
    />,
  );
}

async function click(name: string) {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
  });
}

describe("when the connection is lost during an action", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    for (const action of [
      ...Object.values(actions),
      ...Object.values(digestActions),
    ]) {
      action.mockRejectedValue(new TypeError("Failed to fetch"));
    }
  });

  afterEach(cleanup);

  it("keeps the capture and the retry button", async () => {
    renderEditor({ initialStatus: "failed" });

    await click("もう一度記録する");

    expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "もう一度記録する" }),
    ).toBeTruthy();
  });

  it("keeps the proposal and the accept button", async () => {
    renderEditor({ initialScenario: scenario });

    await click("追加する");

    expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    expect(screen.getByRole("button", { name: "追加する" })).toBeTruthy();
  });

  it("keeps the done scenario and the undo button", async () => {
    renderEditor({
      initialScenario: { ...scenario, doneAt: "2026-12-28T00:41:00Z" },
    });

    await click("取り消す");

    expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    expect(screen.getByRole("button", { name: "取り消す" })).toBeTruthy();
  });

  it("keeps the capture that could not be deleted", async () => {
    renderEditor();

    await click("削除");
    // 確認のモーダルの「削除」。開いている間、後ろのボタンは読み上げの対象から外れる
    await click("削除");

    expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    expect(screen.getByText("牛乳")).toBeTruthy();
  });

  it("keeps the edited text", async () => {
    renderEditor({ initialStatus: "failed" });
    await click("本文を編集");
    const field = screen.getByRole("textbox") as HTMLTextAreaElement;
    fireEvent.input(field, { target: { value: "牛乳と卵" } });

    await act(async () => {
      fireEvent.submit(field.form as HTMLFormElement);
    });

    expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe(
      "牛乳と卵",
    );
  });

  it("keeps the new text and sends it again with the same idempotency key", async () => {
    render(<CaptureComposer />);
    fireEvent.input(screen.getByPlaceholderText("何を残しますか"), {
      target: { value: "牛乳" },
    });

    await click("記録する");

    expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    const field = screen.getByPlaceholderText(
      "何を残しますか",
    ) as HTMLTextAreaElement;
    expect(field.value).toBe("牛乳");

    await click("記録する");
    const keys = actions.createCaptureAction.mock.calls.map(([, formData]) =>
      (formData as FormData).get("idempotencyKey"),
    );
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("keeps the rows of the list and the button for more", async () => {
    render(
      <CaptureListPager
        initialItems={[
          {
            id: "capture-1",
            href: "/captures/capture-1",
            rawText: "牛乳",
            status: "completed",
            timeLabel: "18:00",
            dateTime: "2026-10-04T09:00:00Z",
          },
        ]}
        initialNextCursor="cursor"
        initialHasNextPage
      />,
    );

    await click("さらに表示");

    expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    expect(screen.getByText("牛乳")).toBeTruthy();
    expect(screen.getByRole("button", { name: "さらに表示" })).toBeTruthy();
  });

  it("keeps the row of today that could not be marked as done", async () => {
    render(
      <TodayList
        items={[
          {
            id: "capture-1",
            rawText: "牛乳",
            status: "completed",
            createdAt: "2026-11-10T05:00:00Z",
            updatedAt: "2026-11-10T05:00:00Z",
            scenario,
          },
        ]}
      />,
    );

    await click("完了にする");

    expect(screen.getByRole("alert").textContent).toContain(NETWORK_MESSAGE);
    expect(screen.getByText("牛乳")).toBeTruthy();
  });

  it("keeps the failed digest and the retry button", async () => {
    render(
      <DigestReportCard
        report={{
          id: "report-1",
          kind: "daily",
          periodStart: "2026-11-22",
          timezone: "Asia/Tokyo",
          status: "failed",
          content: null,
          contentVersion: "daily-digest-v1",
          errorCode: "generation_failed",
          generatedAt: null,
        }}
      />,
    );

    await click("もう一度作る");

    expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    expect(screen.getByRole("button", { name: "もう一度作る" })).toBeTruthy();
  });
});

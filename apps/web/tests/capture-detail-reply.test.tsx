// @vitest-environment jsdom

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const {
  deleteCaptureActionMock,
  getCaptureActionMock,
  listCaptureMessagesActionMock,
  replyToCaptureActionMock,
  retryCaptureActionMock,
  updateCaptureActionMock,
} = vi.hoisted(() => ({
  deleteCaptureActionMock: vi.fn(),
  getCaptureActionMock: vi.fn(),
  listCaptureMessagesActionMock: vi.fn(),
  replyToCaptureActionMock: vi.fn(),
  retryCaptureActionMock: vi.fn(),
  updateCaptureActionMock: vi.fn(),
}));

vi.mock("@/features/capture/actions", () => ({
  deleteCaptureAction: deleteCaptureActionMock,
  getCaptureAction: getCaptureActionMock,
  listCaptureMessagesAction: listCaptureMessagesActionMock,
  replyToCaptureAction: replyToCaptureActionMock,
  retryCaptureAction: retryCaptureActionMock,
  updateCaptureAction: updateCaptureActionMock,
}));

import { CaptureDetailEditor } from "@/features/capture/capture-detail-editor";

const question = {
  position: 1,
  role: "assistant",
  body: "買いますか。",
  createdAt: "2026-12-28T00:23:00Z",
};
const reply = {
  position: 2,
  role: "user",
  body: "買い物に入れて",
  createdAt: "2026-12-28T00:41:00Z",
};
const secondQuestion = {
  position: 3,
  role: "assistant",
  body: "どの店で買いますか。",
  createdAt: "2026-12-28T00:42:00Z",
};
const capture = {
  id: "capture-1",
  rawText: "牛乳",
  status: "pending",
  createdAt: "2026-12-28T00:23:00Z",
  updatedAt: "2026-12-28T00:41:00Z",
};

function renderEditor(
  overrides: Partial<Parameters<typeof CaptureDetailEditor>[0]> = {},
) {
  return render(
    <CaptureDetailEditor
      captureId="capture-1"
      defaultValue="牛乳"
      initialStatus="completed"
      timeLabel="12月28日 00:23"
      initialClarificationText="買いますか。"
      initialMessages={[question]}
      {...overrides}
    />,
  );
}

async function send(text: string) {
  fireEvent.change(screen.getByLabelText("返信を書く"), {
    target: { value: text },
  });
  fireEvent.click(screen.getByRole("button", { name: "送る" }));
  await act(async () => {
    await Promise.resolve();
  });
}

describe("CaptureDetailEditor replies", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("shows the thread, the 聞き返し status and the reply field for a waiting question", () => {
    renderEditor();

    expect(screen.getByText("やり取り")).toBeTruthy();
    expect(screen.getByText("買いますか。")).toBeTruthy();
    expect(screen.getByText("聞き返し")).toBeTruthy();
    expect(screen.getByLabelText("返信を書く")).toBeTruthy();
    expect(screen.getByRole("button", { name: "送る" })).toBeTruthy();
  });

  it("does not show the reply field when no question is waiting", () => {
    renderEditor({
      initialClarificationText: null,
      initialMessages: [question, reply],
    });

    expect(screen.getByText("やり取り")).toBeTruthy();
    expect(screen.queryByLabelText("返信を書く")).toBeNull();
  });

  it("sends the reply, shows 記録中, hides the field and reloads the thread", async () => {
    replyToCaptureActionMock.mockResolvedValue({
      status: "success",
      data: capture,
    });
    listCaptureMessagesActionMock.mockResolvedValue({
      status: "success",
      data: [question, reply],
    });
    getCaptureActionMock.mockResolvedValue({
      status: "success",
      data: { ...capture, status: "processing" },
    });
    renderEditor();

    await send("買い物に入れて");

    expect(replyToCaptureActionMock).toHaveBeenCalledWith(
      "capture-1",
      "買い物に入れて",
    );
    expect(listCaptureMessagesActionMock).toHaveBeenCalledWith("capture-1");
    expect(screen.getByText("記録中")).toBeTruthy();
    expect(screen.getByText("買い物に入れて")).toBeTruthy();
    expect(screen.queryByLabelText("返信を書く")).toBeNull();
    // 記録し直している間は、本文を書き換えられない
    expect(screen.queryByLabelText("本文を編集")).toBeNull();
  });

  it("polls after the reply and shows the next question with the field again", async () => {
    replyToCaptureActionMock.mockResolvedValue({
      status: "success",
      data: capture,
    });
    listCaptureMessagesActionMock
      .mockResolvedValueOnce({ status: "success", data: [question, reply] })
      .mockResolvedValueOnce({
        status: "success",
        data: [question, reply, secondQuestion],
      });
    getCaptureActionMock.mockResolvedValue({
      status: "success",
      data: {
        ...capture,
        status: "completed",
        route: "clarify",
        clarificationText: "どの店で買いますか。",
      },
    });
    renderEditor();
    await send("買い物に入れて");

    await act(() => vi.advanceTimersByTimeAsync(3000));

    expect(getCaptureActionMock).toHaveBeenCalledWith("capture-1");
    expect(listCaptureMessagesActionMock).toHaveBeenCalledTimes(2);
    expect(screen.getByText("どの店で買いますか。")).toBeTruthy();
    expect(screen.getByLabelText("返信を書く")).toBeTruthy();
    expect(screen.queryByText("記録中")).toBeNull();
  });

  it("does not reload the thread when the answer settled the route", async () => {
    replyToCaptureActionMock.mockResolvedValue({
      status: "success",
      data: capture,
    });
    listCaptureMessagesActionMock.mockResolvedValue({
      status: "success",
      data: [question, reply],
    });
    getCaptureActionMock.mockResolvedValue({
      status: "success",
      data: { ...capture, status: "completed", route: "shopping" },
    });
    renderEditor();
    await send("買い物に入れて");

    await act(() => vi.advanceTimersByTimeAsync(3000));

    expect(listCaptureMessagesActionMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByLabelText("返信を書く")).toBeNull();
    expect(screen.getByText("買い物に入れて")).toBeTruthy();
  });

  it("keeps the field and what was typed, and shows the message, when sending fails", async () => {
    replyToCaptureActionMock.mockResolvedValue({
      status: "error",
      message: "いまは返信できません。記録を開き直してください。",
    });
    renderEditor();

    await send("買い物に入れて");

    expect(
      screen.getByText("いまは返信できません。記録を開き直してください。"),
    ).toBeTruthy();
    const field = screen.getByLabelText("返信を書く") as HTMLTextAreaElement;
    expect(field.value).toBe("買い物に入れて");
    expect(listCaptureMessagesActionMock).not.toHaveBeenCalled();
    expect(screen.queryByText("記録中")).toBeNull();
  });

  it("does not call the action for a blank reply and says so", async () => {
    renderEditor();

    await send("   ");

    expect(replyToCaptureActionMock).not.toHaveBeenCalled();
    expect(screen.getByText("返信を入力してください。")).toBeTruthy();
  });

  it("does not show the reply field while the capture is being processed", () => {
    renderEditor({
      initialStatus: "processing",
      initialClarificationText: null,
    });

    expect(screen.queryByLabelText("返信を書く")).toBeNull();
    expect(screen.getByText("記録中")).toBeTruthy();
  });
});

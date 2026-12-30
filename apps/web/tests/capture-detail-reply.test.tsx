// @vitest-environment jsdom

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { isRedirectError } from "next/dist/client/components/redirect-error";
import { redirect } from "next/navigation";
import { Component, type ReactNode } from "react";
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
  acceptCaptureScenarioAction: vi.fn(),
  unmarkScenarioDoneAction: vi.fn(),
  deleteCaptureAction: deleteCaptureActionMock,
  getCaptureAction: getCaptureActionMock,
  listCaptureMessagesAction: listCaptureMessagesActionMock,
  replyToCaptureAction: replyToCaptureActionMock,
  retryCaptureAction: retryCaptureActionMock,
  updateCaptureAction: updateCaptureActionMock,
}));

import { CaptureDetailEditor } from "@/features/capture/capture-detail-editor";

class CatchError extends Component<{
  children: ReactNode;
  onError: (error: unknown) => void;
}> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    this.props.onError(error);
  }

  render() {
    return this.state.failed ? null : this.props.children;
  }
}

const question = {
  position: 1,
  role: "assistant" as const,
  body: "買いますか。",
  createdAt: "2026-12-28T00:23:00Z",
};
const reply = {
  position: 2,
  role: "user" as const,
  body: "買い物に入れて",
  createdAt: "2026-12-28T00:41:00Z",
};
const secondQuestion = {
  position: 3,
  role: "assistant" as const,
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
  fireEvent.input(screen.getByLabelText("返信を書く"), {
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
    expect(screen.queryByRole("button", { name: "送る" })).toBeNull();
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

  it("does not open the field again before the next question is in the thread", async () => {
    replyToCaptureActionMock.mockResolvedValue({
      status: "success",
      data: capture,
    });
    let finishReload: (value: unknown) => void = () => undefined;
    listCaptureMessagesActionMock
      .mockResolvedValueOnce({ status: "success", data: [question, reply] })
      .mockReturnValueOnce(
        new Promise((resolve) => {
          finishReload = resolve;
        }),
      );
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

    expect(screen.queryByLabelText("返信を書く")).toBeNull();
    expect(screen.getByText("記録中")).toBeTruthy();

    await act(async () => {
      finishReload({
        status: "success",
        data: [question, reply, secondQuestion],
      });
    });

    expect(screen.getByText("どの店で買いますか。")).toBeTruthy();
    expect(screen.getByLabelText("返信を書く")).toBeTruthy();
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
      message:
        "状態が変わったため、操作できませんでした。画面を読み込み直してください",
    });
    renderEditor();

    await send("買い物に入れて");

    expect(
      screen.getByText(
        "状態が変わったため、操作できませんでした。画面を読み込み直してください",
      ),
    ).toBeTruthy();
    const field = screen.getByLabelText("返信を書く") as HTMLTextAreaElement;
    expect(field.value).toBe("買い物に入れて");
    expect(listCaptureMessagesActionMock).not.toHaveBeenCalled();
    expect(screen.queryByText("記録中")).toBeNull();
  });

  it("keeps what was typed and shows the network message when the connection is lost", async () => {
    replyToCaptureActionMock.mockRejectedValue(
      new TypeError("Failed to fetch"),
    );
    renderEditor();

    await send("買い物に入れて");

    expect(screen.getByRole("alert").textContent).toContain(
      "通信に失敗しました",
    );
    const field = screen.getByLabelText("返信を書く") as HTMLTextAreaElement;
    expect(field.value).toBe("買い物に入れて");
  });

  it("lets the redirect to the login of the action through", async () => {
    replyToCaptureActionMock.mockImplementation(async () => redirect("/login"));
    const caught: unknown[] = [];
    const consoleError = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);
    render(
      <CatchError onError={(error) => caught.push(error)}>
        <CaptureDetailEditor
          captureId="capture-1"
          defaultValue="牛乳"
          initialStatus="completed"
          timeLabel="12月28日 00:23"
          initialClarificationText="買いますか。"
          initialMessages={[question]}
        />
      </CatchError>,
    );

    await send("買い物に入れて");

    expect(caught).toHaveLength(1);
    expect(isRedirectError(caught[0])).toBe(true);
    consoleError.mockRestore();
  });

  it("puts the send button inside the panel of the field once text is typed", () => {
    renderEditor();
    const field = screen.getByLabelText("返信を書く") as HTMLTextAreaElement;

    fireEvent.input(field, { target: { value: "買う" } });

    const button = screen.getByRole("button", { name: "送る" });
    const panel = field.closest('[data-slot="capture-reply-panel"]');
    expect(panel?.contains(button)).toBe(true);
  });

  it("shows the failure outside the panel of the field", () => {
    renderEditor();
    const field = screen.getByLabelText("返信を書く") as HTMLTextAreaElement;

    fireEvent.submit(field.form as HTMLFormElement);

    const panel = field.closest('[data-slot="capture-reply-panel"]');
    expect(panel).not.toBeNull();
    expect(panel?.contains(screen.getByRole("alert"))).toBe(false);
  });

  it("does not call the action for a blank reply and says so", async () => {
    renderEditor();
    const field = screen.getByLabelText("返信を書く") as HTMLTextAreaElement;

    fireEvent.input(field, { target: { value: "   " } });
    expect(screen.queryByRole("button", { name: "送る" })).toBeNull();
    fireEvent.submit(field.form as HTMLFormElement);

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

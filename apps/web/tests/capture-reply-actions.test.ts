import { beforeEach, describe, expect, it, vi } from "vitest";

const {
  listCaptureMessagesFromApiMock,
  notFoundMock,
  redirectMock,
  replyToCaptureFromApiMock,
  revalidatePathMock,
} = vi.hoisted(() => ({
  listCaptureMessagesFromApiMock: vi.fn(),
  notFoundMock: vi.fn(),
  redirectMock: vi.fn(),
  replyToCaptureFromApiMock: vi.fn(),
  revalidatePathMock: vi.fn(),
}));

vi.mock("@/lib/api/capture", () => ({
  listCaptureMessagesFromApi: listCaptureMessagesFromApiMock,
  replyToCaptureFromApi: replyToCaptureFromApiMock,
}));
vi.mock("next/navigation", () => ({
  notFound: notFoundMock,
  redirect: redirectMock,
}));
vi.mock("next/cache", () => ({ revalidatePath: revalidatePathMock }));

import {
  listCaptureMessagesAction,
  replyToCaptureAction,
} from "@/features/capture/actions";

const pending = {
  id: "capture-1",
  rawText: "牛乳",
  status: "pending",
  createdAt: "2026-12-28T00:23:00Z",
  updatedAt: "2026-12-28T00:41:00Z",
};

function problem(status: number) {
  return {
    ok: false,
    error: {
      kind: "problem",
      problem: {
        type: `https://api.misura.example/problems/p-${status}`,
        title: "Some English title",
        status,
        detail: "Some English detail.",
        requestId: `req-${status}`,
      },
    },
  };
}

describe("replyToCaptureAction", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("sends the reply and revalidates the list and the detail", async () => {
    replyToCaptureFromApiMock.mockResolvedValue({ ok: true, data: pending });

    const state = await replyToCaptureAction("capture-1", "買い物に入れて");

    expect(replyToCaptureFromApiMock).toHaveBeenCalledWith(
      "capture-1",
      "買い物に入れて",
    );
    expect(revalidatePathMock).toHaveBeenCalledWith("/captures");
    expect(revalidatePathMock).toHaveBeenCalledWith("/captures/capture-1");
    expect(state).toEqual({ status: "success", data: pending });
  });

  it.each(["", "   ", "\n\t"])(
    "rejects an empty reply (%j) without calling the API",
    async (body) => {
      const state = await replyToCaptureAction("capture-1", body);

      expect(replyToCaptureFromApiMock).not.toHaveBeenCalled();
      expect(state).toEqual({
        status: "error",
        message: "返信を入力してください。",
      });
    },
  );

  it("rejects an empty capture id without calling the API", async () => {
    const state = await replyToCaptureAction("", "返信");

    expect(replyToCaptureFromApiMock).not.toHaveBeenCalled();
    expect(state.status).toBe("error");
  });

  it("explains a 409 as a capture that cannot be replied to now", async () => {
    replyToCaptureFromApiMock.mockResolvedValue(problem(409));

    const state = await replyToCaptureAction("capture-1", "返信");

    expect(state).toEqual({
      status: "error",
      message:
        "状態が変わったため、操作できませんでした。画面を読み込み直してください",
    });
    expect(revalidatePathMock).not.toHaveBeenCalled();
  });

  it("asks to wait on a 429", async () => {
    replyToCaptureFromApiMock.mockResolvedValue(problem(429));

    const state = await replyToCaptureAction("capture-1", "返信");

    expect(state.status).toBe("error");
    if (state.status === "error") {
      expect(state.message).toContain("少し待って");
    }
  });
});

describe("listCaptureMessagesAction", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("returns the messages", async () => {
    const messages = [
      {
        position: 1,
        role: "assistant",
        body: "買いますか。",
        createdAt: "2026-12-28T00:23:00Z",
      },
    ];
    listCaptureMessagesFromApiMock.mockResolvedValue({
      ok: true,
      data: messages,
    });

    const state = await listCaptureMessagesAction("capture-1");

    expect(listCaptureMessagesFromApiMock).toHaveBeenCalledWith("capture-1");
    expect(state).toEqual({ status: "success", data: messages });
  });

  it("returns an error state for an empty id without calling the API", async () => {
    const state = await listCaptureMessagesAction("");

    expect(listCaptureMessagesFromApiMock).not.toHaveBeenCalled();
    expect(state.status).toBe("error");
  });

  it("returns an error state when the API fails", async () => {
    listCaptureMessagesFromApiMock.mockResolvedValue(problem(500));

    const state = await listCaptureMessagesAction("capture-1");

    expect(state.status).toBe("error");
  });
});

import { beforeEach, describe, expect, it, vi } from "vitest";

const { createCaptureReplyMock, getServerApiContextMock, listMessagesMock } =
  vi.hoisted(() => ({
    createCaptureReplyMock: vi.fn(),
    getServerApiContextMock: vi.fn(),
    listMessagesMock: vi.fn(),
  }));

vi.mock("server-only", () => ({}));
vi.mock("@misura/api-client", () => ({
  createCaptureReply: createCaptureReplyMock,
  listCaptureMessages: listMessagesMock,
}));
vi.mock("@/lib/api/server-context", () => ({
  getServerApiContext: getServerApiContextMock,
}));

import {
  listCaptureMessagesFromApi,
  replyToCaptureFromApi,
} from "@/lib/api/capture";

const context = {
  ok: true,
  baseUrl: "https://api.misura.example",
  accessToken: "access-token",
};

describe("replyToCaptureFromApi", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getServerApiContextMock.mockResolvedValue(context);
  });

  it("posts the reply body and returns the capture back in pending", async () => {
    const capture = {
      id: "capture-1",
      rawText: "牛乳",
      status: "pending",
      createdAt: "2026-12-28T00:23:00Z",
      updatedAt: "2026-12-28T00:41:00Z",
    };
    createCaptureReplyMock.mockResolvedValue({
      data: { data: capture },
      error: undefined,
      response: new Response(null, { status: 202 }),
    });

    const result = await replyToCaptureFromApi("capture-1", "買い物に入れて");

    expect(createCaptureReplyMock).toHaveBeenCalledWith({
      baseUrl: "https://api.misura.example",
      auth: "access-token",
      path: { capture_id: "capture-1" },
      body: { body: "買い物に入れて" },
    });
    expect(result).toEqual({ ok: true, data: capture });
  });

  it("returns the problem of a 409 as a failure", async () => {
    createCaptureReplyMock.mockResolvedValue({
      data: undefined,
      error: {
        type: "https://api.misura.example/problems/capture-not-repliable",
        title: "Capture cannot be replied to",
        status: 409,
        detail: "Only a capture waiting for a reply can be answered.",
        requestId: "req-1",
      },
      response: new Response(null, { status: 409 }),
    });

    const result = await replyToCaptureFromApi("capture-1", "返信");

    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.kind).toBe("problem");
    }
  });

  it("does not call the API without an authenticated context", async () => {
    getServerApiContextMock.mockResolvedValue({
      ok: false,
      error: { kind: "unauthenticated" },
    });

    const result = await replyToCaptureFromApi("capture-1", "返信");

    expect(createCaptureReplyMock).not.toHaveBeenCalled();
    expect(result.ok).toBe(false);
  });
});

describe("listCaptureMessagesFromApi", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getServerApiContextMock.mockResolvedValue(context);
  });

  it("returns the messages of the capture in the order of the API", async () => {
    const messages = [
      {
        position: 1,
        role: "assistant",
        body: "買いますか。",
        createdAt: "2026-12-28T00:23:00Z",
      },
      {
        position: 2,
        role: "user",
        body: "買う",
        createdAt: "2026-12-28T00:41:00Z",
      },
    ];
    listMessagesMock.mockResolvedValue({
      data: { data: messages },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    const result = await listCaptureMessagesFromApi("capture-1");

    expect(listMessagesMock).toHaveBeenCalledWith({
      baseUrl: "https://api.misura.example",
      auth: "access-token",
      path: { capture_id: "capture-1" },
    });
    expect(result).toEqual({ ok: true, data: messages });
  });

  it("does not call the API without an authenticated context", async () => {
    getServerApiContextMock.mockResolvedValue({
      ok: false,
      error: { kind: "unauthenticated" },
    });

    const result = await listCaptureMessagesFromApi("capture-1");

    expect(listMessagesMock).not.toHaveBeenCalled();
    expect(result.ok).toBe(false);
  });
});

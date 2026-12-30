import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const {
  getCaptureFromApiMock,
  listCaptureMessagesFromApiMock,
  notFoundMock,
  requireUserMock,
} = vi.hoisted(() => ({
  getCaptureFromApiMock: vi.fn(),
  listCaptureMessagesFromApiMock: vi.fn(),
  notFoundMock: vi.fn(),
  requireUserMock: vi.fn(),
}));

vi.mock("@/lib/api/capture", () => ({
  getCaptureFromApi: getCaptureFromApiMock,
  listCaptureMessagesFromApi: listCaptureMessagesFromApiMock,
}));
vi.mock("@/features/capture/actions", () => ({
  acceptCaptureScenarioAction: vi.fn(),
  unmarkScenarioDoneAction: vi.fn(),
  deleteCaptureAction: vi.fn(),
  getCaptureAction: vi.fn(),
  listCaptureMessagesAction: vi.fn(),
  replyToCaptureAction: vi.fn(),
  retryCaptureAction: vi.fn(),
  updateCaptureAction: vi.fn(),
}));
vi.mock("@/lib/auth/require-user", () => ({
  requireUser: requireUserMock,
}));
vi.mock("next/navigation", () => ({
  notFound: notFoundMock,
  redirect: vi.fn(),
}));

import CaptureDetailPage from "@/app/(app)/captures/[captureId]/page";
import CaptureNotFound from "@/app/(app)/captures/[captureId]/not-found";

describe("CaptureDetailPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listCaptureMessagesFromApiMock.mockResolvedValue({ ok: true, data: [] });
  });

  it("renders the fetched capture in the detail editor", async () => {
    getCaptureFromApiMock.mockResolvedValue({
      ok: true,
      data: {
        id: "capture-1",
        rawText: "牛乳を買う",
        status: "pending",
        createdAt: "2026-10-04T09:30:00Z",
        updatedAt: "2026-10-04T09:30:00Z",
      },
    });

    const html = renderToStaticMarkup(
      await CaptureDetailPage({
        params: Promise.resolve({ captureId: "capture-1" }),
      }),
    );

    expect(requireUserMock).toHaveBeenCalledOnce();
    expect(getCaptureFromApiMock).toHaveBeenCalledWith("capture-1");
    expect(html).toContain("10月4日 18:30");
    expect(html).toContain("牛乳を買う");
    expect(html).toContain("記録中");
    // 書き換えられる状態(まだ処理が始まっていない)なので、編集のアイコンが出る
    expect(html).toContain('aria-label="本文を編集"');
    expect(html).toContain('href="/captures"');
    expect(html).toContain("削除");
    expect(html).not.toContain("保存する");
    expect(html).not.toContain("削除する");
  });

  it("shows the done label and the undo button when the scenario is done", async () => {
    getCaptureFromApiMock.mockResolvedValue({
      ok: true,
      data: {
        id: "capture-1",
        rawText: "牛乳を買う",
        status: "completed",
        createdAt: "2026-10-04T09:30:00Z",
        updatedAt: "2026-10-04T09:30:00Z",
        scenario: {
          route: "shopping",
          status: "accepted",
          title: "牛乳",
          policyVersion: "capture-scenario-v1",
          dueAt: null,
          doneAt: "2026-10-04T10:00:00Z",
        },
      },
    });

    const html = renderToStaticMarkup(
      await CaptureDetailPage({
        params: Promise.resolve({ captureId: "capture-1" }),
      }),
    );

    expect(html).toContain("完了");
    expect(html).toContain("取り消す");
    expect(html).not.toContain("完了済み");
    expect(html).not.toContain("未完了に戻す");
    // 完了した記録は、API が書き換えを許さないので、編集のアイコンを出さない
    expect(html).not.toContain('aria-label="本文を編集"');
  });

  it("does not show the undo button while the scenario is not done", async () => {
    getCaptureFromApiMock.mockResolvedValue({
      ok: true,
      data: {
        id: "capture-1",
        rawText: "牛乳を買う",
        status: "completed",
        createdAt: "2026-10-04T09:30:00Z",
        updatedAt: "2026-10-04T09:30:00Z",
        scenario: {
          route: "shopping",
          status: "proposed",
          title: "牛乳",
          policyVersion: "capture-scenario-v1",
          dueAt: null,
          doneAt: null,
        },
      },
    });

    const html = renderToStaticMarkup(
      await CaptureDetailPage({
        params: Promise.resolve({ captureId: "capture-1" }),
      }),
    );

    expect(html).not.toContain("取り消す");
    expect(html).toContain("ピックアップ");
    expect(html).toContain("追加する");
  });

  it("renders the not-found boundary for a missing capture", async () => {
    getCaptureFromApiMock.mockResolvedValue({
      ok: false,
      error: {
        kind: "problem",
        problem: {
          type: "https://api.misura.example/problems/not-found",
          title: "Not found",
          status: 404,
          detail: "Capture was not found.",
          requestId: "request-404",
        },
      },
    });
    notFoundMock.mockImplementation(() => {
      throw new Error("NEXT_NOT_FOUND");
    });

    await expect(
      CaptureDetailPage({
        params: Promise.resolve({ captureId: "missing" }),
      }),
    ).rejects.toThrow("NEXT_NOT_FOUND");
    expect(notFoundMock).toHaveBeenCalledOnce();
  });

  it("offers a way back to the captures list from the not-found view", () => {
    const html = renderToStaticMarkup(<CaptureNotFound />);

    expect(html).toContain("記録が見つかりません");
    expect(html).toContain('href="/captures"');
  });
  it("loads the messages of the capture and shows the thread and the reply field", async () => {
    getCaptureFromApiMock.mockResolvedValue({
      ok: true,
      data: {
        id: "capture-1",
        rawText: "牛乳",
        status: "completed",
        route: "clarify",
        clarificationText: "買いますか。",
        createdAt: "2026-12-27T15:23:00Z",
        updatedAt: "2026-12-27T15:23:00Z",
      },
    });
    listCaptureMessagesFromApiMock.mockResolvedValue({
      ok: true,
      data: [
        {
          position: 1,
          role: "assistant",
          body: "買いますか。",
          createdAt: "2026-12-27T15:23:00Z",
        },
      ],
    });

    const html = renderToStaticMarkup(
      await CaptureDetailPage({
        params: Promise.resolve({ captureId: "capture-1" }),
      }),
    );

    expect(listCaptureMessagesFromApiMock).toHaveBeenCalledWith("capture-1");
    expect(html).toContain("やり取り");
    expect(html).toContain("買いますか。");
    expect(html).toContain("00:23");
    expect(html).toContain("返信を書く");
  });

  it("still shows the capture when the messages cannot be loaded", async () => {
    getCaptureFromApiMock.mockResolvedValue({
      ok: true,
      data: {
        id: "capture-1",
        rawText: "牛乳",
        status: "completed",
        route: "clarify",
        clarificationText: "買いますか。",
        createdAt: "2026-12-27T15:23:00Z",
        updatedAt: "2026-12-27T15:23:00Z",
      },
    });
    listCaptureMessagesFromApiMock.mockResolvedValue({
      ok: false,
      error: { kind: "network" },
    });

    const html = renderToStaticMarkup(
      await CaptureDetailPage({
        params: Promise.resolve({ captureId: "capture-1" }),
      }),
    );

    expect(html).toContain("牛乳");
    expect(html).toContain("買いますか。");
    expect(html).not.toContain("やり取り");
  });
});

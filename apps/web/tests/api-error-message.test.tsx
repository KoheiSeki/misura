import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn() }),
}));

import { ApiErrorMessage } from "@/components/ui/api-error-message";

describe("ApiErrorMessage", () => {
  it("offers a reload for a network failure", () => {
    const html = renderToStaticMarkup(
      <ApiErrorMessage error={{ kind: "network", message: "fetch failed" }} />,
    );

    expect(html).toContain("通信に失敗しました");
    expect(html).toContain("もう一度読み込む");
    expect(html).not.toContain("fetch failed");
  });

  it("offers the login for an expired session", () => {
    const html = renderToStaticMarkup(
      <ApiErrorMessage
        error={{
          kind: "problem",
          problem: {
            type: "t",
            title: "Unauthorized",
            status: 401,
            detail: "Authentication is required.",
            requestId: "r",
          },
        }}
      />,
    );

    expect(html).toContain("ログインの有効期限が切れました");
    expect(html).toContain('href="/login"');
    expect(html).toContain("ログインする");
  });

  it("shows the request id only for a server failure", () => {
    const server = renderToStaticMarkup(
      <ApiErrorMessage
        error={{
          kind: "problem",
          problem: {
            type: "t",
            title: "Internal",
            status: 500,
            detail: "x",
            requestId: "req-500",
          },
        }}
      />,
    );
    const forbidden = renderToStaticMarkup(
      <ApiErrorMessage
        error={{
          kind: "problem",
          problem: {
            type: "t",
            title: "Forbidden",
            status: 403,
            detail: "x",
            requestId: "req-403",
          },
        }}
      />,
    );

    expect(server).toContain("参照 ID: req-500");
    expect(forbidden).not.toContain("参照 ID");
  });

  it("sends a missing page back to the today screen", () => {
    const html = renderToStaticMarkup(
      <ApiErrorMessage
        error={{
          kind: "problem",
          problem: {
            type: "t",
            title: "Not Found",
            status: 404,
            detail: "x",
            requestId: "r",
          },
        }}
      />,
    );

    expect(html).toContain("ページが見つかりません");
    expect(html).toContain('href="/today"');
    expect(html).toContain("今日へ戻る");
  });

  it("shows nothing for an aborted request", () => {
    expect(
      renderToStaticMarkup(<ApiErrorMessage error={{ kind: "aborted" }} />),
    ).toBe("");
  });
});

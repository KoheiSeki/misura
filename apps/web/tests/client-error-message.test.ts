import { describe, expect, it } from "vitest";
import {
  presentApiClientError,
  shouldOfferReLogin,
} from "@/lib/api/client-error-message";
import type { ApiProblem } from "@/lib/api/request-api";

function problem(status: number, extra: Partial<ApiProblem> = {}): ApiProblem {
  return {
    type: `https://api.misura.example/problems/p-${status}`,
    title: "Some English title",
    status,
    detail: "Some English detail.",
    requestId: `req-${status}`,
    ...extra,
  };
}

const TECHNICAL_WORDS = ["認証", "不正な応答", "JSON", "リソース", "pointer"];

describe("shouldOfferReLogin", () => {
  it("offers re-login only for API 401 problems", () => {
    expect(shouldOfferReLogin({ kind: "problem", problem: problem(401) })).toBe(
      true,
    );
    expect(shouldOfferReLogin({ kind: "unauthenticated", message: "x" })).toBe(
      false,
    );
    expect(shouldOfferReLogin({ kind: "problem", problem: problem(500) })).toBe(
      false,
    );
  });
});

describe("presentApiClientError", () => {
  it("maps network errors", () => {
    expect(
      presentApiClientError({ kind: "network", message: "fetch failed" }),
    ).toEqual({
      message: "通信に失敗しました。接続を確認して、もう一度お試しください",
      action: "reload",
    });
  });

  it("maps timeout errors", () => {
    expect(
      presentApiClientError({ kind: "timeout", message: "timed out" }),
    ).toEqual({
      message: "応答がありませんでした。しばらくして、もう一度お試しください",
      action: "reload",
    });
  });

  it("tells an API 401 from a client-side unauthenticated state, both with a login action", () => {
    expect(
      presentApiClientError({ kind: "problem", problem: problem(401) }),
    ).toEqual({ message: "ログインの有効期限が切れました", action: "login" });
    expect(
      presentApiClientError({ kind: "unauthenticated", message: "x" }),
    ).toEqual({ message: "ログインが必要です", action: "login" });
  });

  it("maps 403 without an action", () => {
    expect(
      presentApiClientError({ kind: "problem", problem: problem(403) }),
    ).toEqual({ message: "この操作は、できません" });
  });

  it("maps 404 to the not-found message with a way home", () => {
    expect(
      presentApiClientError({ kind: "problem", problem: problem(404) }),
    ).toEqual({ message: "ページが見つかりません", action: "home" });
  });

  it("maps server failures and adds the request id only there", () => {
    for (const status of [500, 503]) {
      expect(
        presentApiClientError({ kind: "problem", problem: problem(status) }),
      ).toEqual({
        message: "問題が発生しました。もう一度お試しください",
        action: "reload",
        requestId: `req-${status}`,
      });
    }
    expect(
      presentApiClientError({ kind: "invalid-response", message: "bad" }),
    ).toEqual({
      message: "問題が発生しました。もう一度お試しください",
      action: "reload",
    });
  });

  it("does not show a request id for client errors", () => {
    const result = presentApiClientError({
      kind: "problem",
      problem: problem(409),
    });

    expect(result).not.toBeNull();
    expect(result).not.toHaveProperty("requestId");
  });

  it("asks to check the input for 400 and 422 and keeps the field errors", () => {
    const result = presentApiClientError({
      kind: "problem",
      problem: problem(422, {
        errors: [{ pointer: "/rawText", detail: "too long", code: "too_long" }],
      }),
    });

    expect(result).toMatchObject({
      message: "入力内容を確認して、もう一度お試しください",
      fieldErrors: [{ pointer: "/rawText", detail: "too long" }],
    });
  });

  it("returns null for an aborted request", () => {
    expect(presentApiClientError({ kind: "aborted" })).toBeNull();
  });

  it("never shows the API's English title or detail, or technical words", () => {
    const kinds = [
      { kind: "network", message: "fetch failed" },
      { kind: "timeout", message: "timed out" },
      { kind: "invalid-response", message: "bad json" },
      { kind: "unauthenticated", message: "Authentication is required." },
      ...[400, 401, 403, 404, 409, 422, 500, 503].map((status) => ({
        kind: "problem",
        problem: problem(status),
      })),
    ] as Parameters<typeof presentApiClientError>[0][];

    for (const error of kinds) {
      const message = presentApiClientError(error)?.message ?? "";
      expect(message).not.toContain("English");
      expect(message).not.toContain("Authentication");
      for (const word of TECHNICAL_WORDS) {
        expect(message).not.toContain(word);
      }
    }
  });
});

describe("presentApiClientError for 409", () => {
  it("says the state has changed and asks to reload, without a request id", () => {
    const presentation = presentApiClientError({
      kind: "problem",
      problem: problem(409),
    });

    expect(presentation).toEqual({
      message:
        "状態が変わったため、操作できませんでした。画面を読み込み直してください",
      action: "reload",
    });
  });
});

describe("presentApiClientError for 429", () => {
  it("asks the user to wait, without a re-login or a reload action", () => {
    const presentation = presentApiClientError({
      kind: "problem",
      problem: problem(429),
    });

    expect(presentation).not.toBeNull();
    expect(presentation?.message).toContain("少し待って");
    expect(presentation?.action).toBeUndefined();
    for (const word of TECHNICAL_WORDS) {
      expect(presentation?.message).not.toContain(word);
    }
  });

  it("does not offer re-login", () => {
    expect(shouldOfferReLogin({ kind: "problem", problem: problem(429) })).toBe(
      false,
    );
  });
});

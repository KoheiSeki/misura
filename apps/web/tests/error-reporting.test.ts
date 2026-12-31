import type { ErrorEvent } from "@sentry/nextjs";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getErrorReportingOptions } from "@/lib/error-reporting";

const PRIVATE_TEXT = "母の病院に電話する";

function prepare(event: Partial<ErrorEvent>): string {
  vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", "https://key@sentry.invalid/1");
  const options = getErrorReportingOptions();
  return JSON.stringify(
    options?.beforeSend({ type: undefined, ...event } as ErrorEvent),
  );
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("getErrorReportingOptions", () => {
  it("returns nothing without a DSN", () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", "");

    expect(getErrorReportingOptions()).toBeNull();
  });

  it("carries the same environment and release as the api", () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", "https://key@sentry.invalid/1");
    vi.stubEnv("NEXT_PUBLIC_MISURA_ENVIRONMENT", "production");
    vi.stubEnv("NEXT_PUBLIC_MISURA_RELEASE", "abc1234");

    expect(getErrorReportingOptions()).toMatchObject({
      environment: "production",
      release: "abc1234",
    });
  });

  it("uses only the listed integrations, so tracing and sessions stay off", () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", "https://key@sentry.invalid/1");

    const kept = getErrorReportingOptions()?.integrations([
      { name: "GlobalHandlers" },
      { name: "BrowserTracing" },
      { name: "BrowserSession" },
      { name: "Console" },
    ]);

    expect(kept).toEqual([{ name: "GlobalHandlers" }]);
  });
});

describe("what is sent", () => {
  it("keeps the type and the place, and drops the message", () => {
    const sent = prepare({
      message: PRIVATE_TEXT,
      exception: {
        values: [
          {
            type: "TypeError",
            value: PRIVATE_TEXT,
            stacktrace: { frames: [{ filename: "app:///a.js", lineno: 3 }] },
          },
        ],
      },
    });

    expect(sent).not.toContain(PRIVATE_TEXT);
    expect(sent).toContain("TypeError");
    expect(sent).toContain('"lineno":3');
  });

  it("drops the request, the user and the attached values", () => {
    const sent = prepare({
      request: { url: `https://app.test/captures?q=${PRIVATE_TEXT}` },
      user: { ip_address: "203.0.113.1" },
      extra: { __serialized__: { text: PRIVATE_TEXT } },
    });

    expect(sent).not.toContain(PRIVATE_TEXT);
    expect(sent).not.toContain("203.0.113.1");
  });

  it("drops the path with the search text, and keeps the route", () => {
    const sent = prepare({
      contexts: {
        nextjs: {
          request_path: `/captures?q=${PRIVATE_TEXT}`,
          router_path: "/captures",
        },
      },
    });

    expect(sent).not.toContain(PRIVATE_TEXT);
    expect(sent).toContain('"router_path":"/captures"');
  });

  it("drops the query from the address of a frame", () => {
    // ページに埋め込まれたコードで起きると、frame の場所がページの URL になる
    const sent = prepare({
      exception: {
        values: [
          {
            type: "Error",
            stacktrace: {
              frames: [
                {
                  filename: `https://app.test/captures?q=${PRIVATE_TEXT}`,
                  abs_path: `https://app.test/captures?q=${PRIVATE_TEXT}`,
                },
              ],
            },
          },
        ],
      },
    });

    expect(sent).not.toContain(PRIVATE_TEXT);
    expect(sent).toContain('"filename":"https://app.test/captures"');
  });
});

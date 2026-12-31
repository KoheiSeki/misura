import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { getMonthlyUsageMock, redirectMock, requireUserMock } = vi.hoisted(
  () => ({
    getMonthlyUsageMock: vi.fn(),
    redirectMock: vi.fn(),
    requireUserMock: vi.fn(),
  }),
);

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({
  redirect: redirectMock,
  useRouter: () => ({ refresh: vi.fn() }),
}));
vi.mock("@/lib/auth/require-user", () => ({ requireUser: requireUserMock }));
vi.mock("@/lib/api/usage", () => ({
  getMonthlyUsageFromApi: getMonthlyUsageMock,
}));

import UsagePage from "@/app/(app)/settings/usage/page";
import { formatUsagePercent } from "@/features/usage/usage-percent";

const usage = {
  periodStart: "2026-12-01",
  limit: 3000,
  totalCount: 1240,
  captureCount: 1000,
  digestCount: 0,
  searchCount: 240,
};

async function render(overrides: Partial<typeof usage> = {}) {
  getMonthlyUsageMock.mockResolvedValue({
    ok: true,
    data: { ...usage, ...overrides },
  });
  return renderToStaticMarkup(await UsagePage());
}

describe("formatUsagePercent", () => {
  it.each([
    [0, "0%"],
    [1, "1% 未満"],
    [29, "1% 未満"],
    [30, "1%"],
    [1240, "41%"],
    [2999, "99%"],
    [3000, "100%"],
    [3010, "100%"],
  ])("shows %i of 3000 calls as %s", (total, label) => {
    expect(formatUsagePercent(total, 3000)).toBe(label);
  });
});

describe("UsagePage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows the share, the count and the limit of this month", async () => {
    const html = await render();

    expect(requireUserMock).toHaveBeenCalledOnce();
    expect(html).toContain('href="/settings"');
    expect(html).toContain("使用量");
    expect(html).toContain("今月 / 12月1日から");
    expect(html).toContain("41%");
    expect(html).toContain("1,240 回 / 上限 3,000 回");
  });

  it("lists the breakdown with bars compared to the largest item", async () => {
    const html = await render();

    expect(html.indexOf("記録の整理")).toBeLessThan(
      html.indexOf("ダイジェスト"),
    );
    expect(html.indexOf("ダイジェスト")).toBeLessThan(html.indexOf("検索"));
    expect(html).toContain('width=\"100%\"');
    expect(html).toContain('width=\"24%\"');
    expect(html).toContain('width=\"0%\"');
    // チャットは、まだ機能が無い
    expect(html).not.toContain("チャット");
  });

  it("draws empty bars before the first call", async () => {
    const html = await render({
      totalCount: 0,
      captureCount: 0,
      searchCount: 0,
    });

    expect(html).toContain("0 回 / 上限 3,000 回");
    expect(html).not.toContain("NaN");
    expect(html).not.toContain('width=\"100%\"');
  });

  it.each([
    [2999, false],
    [3000, true],
    [3010, true],
  ])("tells about the limit at %i of 3000 calls: %s", async (total, shown) => {
    const html = await render({ totalCount: total });

    expect(html.includes("今月の上限に達しました。来月 1 日に戻ります")).toBe(
      shown,
    );
  });

  it("shows an API failure without leaving the page", async () => {
    getMonthlyUsageMock.mockResolvedValue({
      ok: false,
      error: { kind: "network", message: "fetch failed" },
    });

    const html = renderToStaticMarkup(await UsagePage());

    expect(html).toContain("通信に失敗しました");
    expect(html).toContain('href="/settings"');
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("goes to the login page when the session is gone", async () => {
    getMonthlyUsageMock.mockResolvedValue({
      ok: false,
      error: {
        kind: "unauthenticated",
        message: "Authentication is required.",
      },
    });
    redirectMock.mockImplementation(() => {
      throw new Error("NEXT_REDIRECT");
    });

    await expect(UsagePage()).rejects.toThrow("NEXT_REDIRECT");
    expect(redirectMock).toHaveBeenCalledWith("/login");
  });
});

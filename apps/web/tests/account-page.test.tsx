import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { createClientMock, getCurrentUserMock, redirectMock } = vi.hoisted(
  () => ({
    createClientMock: vi.fn(),
    getCurrentUserMock: vi.fn(),
    redirectMock: vi.fn(),
  }),
);

vi.mock("next/font/google", () => ({
  Noto_Sans_JP: () => ({ variable: "--font-capture-body" }),
  Shippori_Mincho: () => ({ variable: "--font-capture-display" }),
}));
vi.mock("next/navigation", () => ({
  redirect: redirectMock,
  useRouter: () => ({ refresh: vi.fn() }),
}));
vi.mock("@/lib/auth/server", () => ({ createClient: createClientMock }));
vi.mock("@/lib/api/server", () => ({
  getCurrentUserFromApi: getCurrentUserMock,
}));

import AccountPage from "@/app/(app)/settings/account/page";

const user = {
  id: "11111111-1111-4111-8111-111111111111",
  email: "week2@example.com",
};

function mockAuthenticatedUser() {
  createClientMock.mockResolvedValue({
    auth: {
      getUser: vi.fn().mockResolvedValue({ data: { user } }),
    },
  });
}

describe("AccountPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAuthenticatedUser();
  });

  it("leaves the logout to the settings list", async () => {
    getCurrentUserMock.mockResolvedValue({
      ok: true,
      data: { userId: user.id },
    });

    const html = renderToStaticMarkup(await AccountPage());

    expect(html).not.toContain("ログアウト");
  });

  it("shows the signed-in email, a back link and a disabled delete row, without ids", async () => {
    getCurrentUserMock.mockResolvedValue({
      ok: true,
      data: { userId: user.id },
    });

    const html = renderToStaticMarkup(await AccountPage());

    expect(html).toContain(user.email);
    expect(html).not.toContain("ログイン中");
    // メールアドレスを、人の形のアイコンの隣に、主役として出す。アイコンに外ぶちは付けない
    const avatar = html.match(/<svg[^>]*lucide-user-round[^>]*>/)?.[0] ?? "";
    expect(avatar).toContain("text-ink");
    expect(html).not.toContain("bg-soft");
    expect(html).toContain('href="/settings"');
    expect(html).toContain("アカウント削除");
    expect(html.match(/<svg/g)?.length).toBeGreaterThanOrEqual(3);
    expect(html).toContain('aria-disabled="true"');
    expect(html).not.toContain(user.id);
    expect(html).not.toContain("API ID");
    expect(html).not.toContain("font-mono");
  });

  it("does not draw a second header or frame inside the app frame", async () => {
    getCurrentUserMock.mockResolvedValue({
      ok: true,
      data: { userId: user.id },
    });

    const html = renderToStaticMarkup(await AccountPage());

    expect(html).not.toContain("<header");
    expect(html).not.toContain('viewBox="0 0 100 100"');
    expect(html).not.toMatch(/#[0-9a-fA-F]{6}/);
  });

  it("renders network errors without redirecting to login", async () => {
    getCurrentUserMock.mockResolvedValue({
      ok: false,
      error: { kind: "network", message: "fetch failed" },
    });

    const html = renderToStaticMarkup(await AccountPage());

    expect(html).toContain("通信に失敗しました");
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("renders API 401 problems without redirecting to login", async () => {
    getCurrentUserMock.mockResolvedValue({
      ok: false,
      error: {
        kind: "problem",
        problem: {
          type: "https://api.misura.example/problems/unauthorized",
          title: "Unauthorized",
          status: 401,
          detail: "Authentication is required.",
          requestId: "req-401",
        },
      },
    });

    const html = renderToStaticMarkup(await AccountPage());

    expect(html).toContain("ログインの有効期限が切れました");
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("renders API 500 problems without redirecting to login", async () => {
    getCurrentUserMock.mockResolvedValue({
      ok: false,
      error: {
        kind: "problem",
        problem: {
          type: "https://api.misura.example/problems/internal-error",
          title: "Internal server error",
          status: 500,
          detail: "An unexpected error occurred.",
          requestId: "req-500",
        },
      },
    });

    const html = renderToStaticMarkup(await AccountPage());

    expect(html).toContain("問題が発生しました");
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("redirects only client-side unauthenticated failures to login", async () => {
    getCurrentUserMock.mockResolvedValue({
      ok: false,
      error: {
        kind: "unauthenticated",
        message: "Authentication is required.",
      },
    });
    redirectMock.mockImplementation(() => {
      throw new Error("NEXT_REDIRECT");
    });

    await expect(AccountPage()).rejects.toThrow("NEXT_REDIRECT");
    expect(redirectMock).toHaveBeenCalledWith("/login");
  });
});

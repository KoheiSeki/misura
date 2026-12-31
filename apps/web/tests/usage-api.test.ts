import { beforeEach, describe, expect, it, vi } from "vitest";

const { getServerApiContextMock, getMonthlyUsageMock } = vi.hoisted(() => ({
  getServerApiContextMock: vi.fn(),
  getMonthlyUsageMock: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@misura/api-client", () => ({
  getMonthlyUsage: getMonthlyUsageMock,
}));
vi.mock("@/lib/api/server-context", () => ({
  getServerApiContext: getServerApiContextMock,
}));

import { getMonthlyUsageFromApi } from "@/lib/api/usage";

describe("getMonthlyUsageFromApi", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("reads the usage of the signed-in user", async () => {
    const usage = { periodStart: "2026-12-01", limit: 3000, totalCount: 4 };
    getServerApiContextMock.mockResolvedValue({
      ok: true,
      baseUrl: "https://api.misura.example",
      accessToken: "access-token",
    });
    getMonthlyUsageMock.mockResolvedValue({
      data: { data: usage },
      error: undefined,
      response: new Response(null, { status: 200 }),
    });

    const result = await getMonthlyUsageFromApi();

    expect(getMonthlyUsageMock).toHaveBeenCalledWith({
      baseUrl: "https://api.misura.example",
      auth: "access-token",
    });
    expect(result).toEqual({ ok: true, data: usage });
  });

  it("does not call the API without an authenticated context", async () => {
    const unauthenticated = {
      ok: false,
      error: {
        kind: "unauthenticated",
        message: "Authentication is required.",
      },
    };
    getServerApiContextMock.mockResolvedValue(unauthenticated);

    expect(await getMonthlyUsageFromApi()).toEqual(unauthenticated);
    expect(getMonthlyUsageMock).not.toHaveBeenCalled();
  });
});

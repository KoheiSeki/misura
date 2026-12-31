import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ROUTES, tabForPath } from "@/lib/routes";

describe("ROUTES", () => {
  it("holds the new URL structure", () => {
    expect(ROUTES.today).toBe("/today");
    expect(ROUTES.captures).toBe("/captures");
    expect(ROUTES.views).toBe("/views");
    expect(ROUTES.digest).toBe("/views/digest");
    expect(ROUTES.settings).toBe("/settings");
    expect(ROUTES.usage).toBe("/settings/usage");
    expect(ROUTES.account).toBe("/settings/account");
    expect(ROUTES.about).toBe("/settings/about");
    expect(ROUTES.login).toBe("/login");
  });
});

describe("tabForPath", () => {
  it.each([
    [ROUTES.today, "today"],
    ["/today", "today"],
    [ROUTES.captures, "captures"],
    ["/captures/abc-123", "captures"],
    ["/views", "views"],
    ["/views/digest", "views"],
    ["/settings", "settings"],
    ["/settings/account", "settings"],
    ["/settings/about", "settings"],
    ["/login", null],
    ["/", null],
  ])("maps %s to %s", (path, tab) => {
    expect(tabForPath(path)).toBe(tab);
  });
});

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sourceFiles(path);
    return /\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

describe("old URLs", () => {
  it("are not left anywhere in the source", () => {
    const root = new URL("../src", import.meta.url).pathname;
    const offenders = sourceFiles(root).filter((file) =>
      /["`'](\/captures\/today|\/captures\/digest|\/account)["`'/?]/.test(
        readFileSync(file, "utf8"),
      ),
    );

    expect(offenders).toEqual([]);
  });
});

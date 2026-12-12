import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const css = readFileSync(
  new URL("../src/app/globals.css", import.meta.url),
  "utf8",
);

describe("globals.css", () => {
  it("has no dark theme, since the app has none", () => {
    expect(css).not.toMatch(/^\.dark\s*{/m);
    // `dark:` を使う shadcn の部品が、OS のダークモードで効かないよう、クラスの方式は残す
    expect(css).toContain("@custom-variant dark (&:is(.dark *));");
  });

  it("has no sidebar or chart colors, which nothing reads", () => {
    expect(css).not.toContain("--sidebar");
    expect(css).not.toContain("--color-sidebar");
    expect(css).not.toContain("--chart");
    expect(css).not.toContain("--color-chart");
  });

  it("has no leftover font aliases", () => {
    expect(css).not.toContain("--font-capture");
  });

  it("has no raw oklch palette other than the destructive color", () => {
    const lines = css.split("\n").filter((line) => line.includes("oklch"));

    expect(lines).toHaveLength(1);
    expect(lines[0]).toContain("--destructive");
  });
});

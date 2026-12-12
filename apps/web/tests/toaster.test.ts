import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

describe("Toaster", () => {
  it("sets its theme variables with Tailwind classes, not an inline style", () => {
    // sonner は、通知が出るまで、要素を描かない。そのため、ソースの文字列で確かめる
    const source = readFileSync(
      new URL("../src/components/ui/sonner.tsx", import.meta.url),
      "utf8",
    );

    expect(source).not.toContain("style=");
    expect(source).toContain("[--normal-bg:var(--popover)]");
    expect(source).toContain("[--normal-text:var(--popover-foreground)]");
    expect(source).toContain("[--normal-border:var(--border)]");
    expect(source).toContain("[--border-radius:var(--radius)]");
  });
});

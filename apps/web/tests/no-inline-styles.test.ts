import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sourceFiles(path);
    return /\.tsx$/.test(name) ? [path] : [];
  });
}

describe("styles", () => {
  it("are given with Tailwind classes, not with inline style attributes", () => {
    const root = new URL("../src", import.meta.url).pathname;
    const offenders = sourceFiles(root)
      .filter((file) => /\bstyle=\{/.test(readFileSync(file, "utf8")))
      .map((file) => relative(root, file));

    expect(offenders).toEqual([]);
  });
});

import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// 色の直書きを許す場所。manifest は CSS の変数を読めない
const ALLOWED = new Set(["app/manifest.ts"]);

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sourceFiles(path);
    return /\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

describe("colors", () => {
  it("are written only in the stylesheet, the icons and the allowed files", () => {
    const root = new URL("../src", import.meta.url).pathname;
    const offenders = sourceFiles(root)
      .filter((file) => !ALLOWED.has(relative(root, file)))
      .filter((file) => /#[0-9a-fA-F]{6}\b/.test(readFileSync(file, "utf8")))
      .map((file) => relative(root, file));

    expect(offenders).toEqual([]);
  });
});

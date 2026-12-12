import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { AppMark } from "@/components/app/app-mark";
import { LoadingScreen } from "@/components/app/loading-screen";
import Loading from "@/app/loading";

const css = readFileSync(
  new URL("../src/app/globals.css", import.meta.url),
  "utf8",
);

describe("AppMark while loading", () => {
  it("marks every tick so one dark tick can travel round them", () => {
    const html = renderToStaticMarkup(<AppMark loading />);

    expect(html.match(/animate-loading-tick/g)).toHaveLength(11);
    // 動きを減らす設定のときは、動きを止める(Tailwind の variant で付ける)
    expect(html.match(/motion-reduce:animate-none/g)).toHaveLength(11);
    // 目盛りごとの開始のずれは、inline style ではなく、Tailwind のクラスで付ける
    expect(html).toContain("[--i:0]");
    expect(html).toContain("[--i:10]");
    expect(html).not.toContain("style=");
  });

  it("stays still when it is not loading", () => {
    expect(renderToStaticMarkup(<AppMark />)).not.toContain("animate-");
  });
});

describe("loading animation", () => {
  it("is a Tailwind theme animation, with no hand-written class or media query", () => {
    expect(css).toContain("--animate-loading-tick:");
    expect(css).toContain("@keyframes loading-tick");
    // 手書きのクラスと、手書きの media query は置かない
    expect(css).not.toMatch(/^\.loading-tick/m);
    expect(css).not.toContain("@media");
  });
});

describe("LoadingScreen", () => {
  it("centers the animated mark with the words 読み込み中 and no ellipsis", () => {
    const html = renderToStaticMarkup(<LoadingScreen />);

    expect(html).toContain('role="status"');
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain("animate-loading-tick");
    expect(html).toContain("読み込み中");
    expect(html).not.toContain("読み込み中…");
    expect(html).toContain("place-items-center");
  });

  it("is what the root loading route shows", () => {
    const html = renderToStaticMarkup(<Loading />);

    expect(html).toContain("animate-loading-tick");
    expect(html).not.toContain("読み込み中…");
  });
});

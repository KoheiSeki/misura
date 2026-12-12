import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import CapturesLoading from "@/app/(app)/captures/loading";
import CaptureNotFound from "@/app/(app)/captures/[captureId]/not-found";
import ErrorPage from "@/app/error";
import GlobalError from "@/app/global-error";
import NotFound from "@/app/not-found";
import { CaptureListSkeleton } from "@/features/capture/capture-list-skeleton";

describe("error.tsx", () => {
  it("shows one sentence and a reload, with no card and no 再試行", () => {
    const html = renderToStaticMarkup(
      <ErrorPage error={new Error("x")} reset={vi.fn()} />,
    );

    expect(html).toContain("問題が発生しました。もう一度お試しください");
    expect(html).toContain("もう一度読み込む");
    expect(html).toContain('role="alert"');
    expect(html).not.toContain("再試行");
    expect(html).not.toContain('data-slot="card"');
  });
});

describe("not-found.tsx", () => {
  it("shows the mark, one sentence and a way back to today", () => {
    const html = renderToStaticMarkup(<NotFound />);

    expect(html).toContain("<svg");
    expect(html).toContain("ページが見つかりません");
    expect(html).toContain('href="/today"');
    expect(html).toContain("今日へ戻る");
    expect(html).not.toContain("リンクが古い");
    expect(html).not.toContain("トップへ戻る");
  });

  it("does the same for a missing capture", () => {
    const html = renderToStaticMarkup(<CaptureNotFound />);

    expect(html).toContain("記録が見つかりません");
    expect(html).toContain('href="/captures"');
    expect(html).not.toContain("削除されたか");
    expect(html).not.toMatch(/#[0-9a-fA-F]{6}/);
  });
});

describe("global-error.tsx", () => {
  it("shows the mark, one sentence and a reload, in its own html", () => {
    const html = renderToStaticMarkup(
      <GlobalError error={new Error("x")} reset={vi.fn()} />,
    );

    expect(html).toContain("<html");
    expect(html).toContain("<svg");
    expect(html).toContain("問題が発生しました");
    expect(html).toContain("もう一度読み込む");
    expect(html).not.toContain("再試行");
  });

  it("is styled with Tailwind classes, not inline styles or hex colors", () => {
    const html = renderToStaticMarkup(
      <GlobalError error={new Error("x")} reset={vi.fn()} />,
    );

    expect(html).not.toContain("style=");
    expect(html).not.toMatch(/#[0-9a-fA-F]{6}/);
    expect(html).toContain("bg-field");
    expect(html).toContain("text-ink");
    expect(html).toContain("text-primary");
  });
});

describe("loading skeletons", () => {
  it("draws a thread and nodes, not grey rectangles", () => {
    const html = renderToStaticMarkup(<CaptureListSkeleton />);

    expect(html).toContain('aria-busy="true"');
    expect(html).toContain("記録を読み込んでいます");
    expect(html).toContain("bg-thread");
    expect(html).toContain("rounded-full");
    expect(html).toContain("motion-reduce:animate-none");
    expect(html).not.toContain("h-4 w-full");
  });

  it("uses the same skeleton for the captures route", () => {
    const html = renderToStaticMarkup(<CapturesLoading />);

    expect(html).toContain("記録を読み込んでいます");
    expect(html).not.toContain("読み込み中…");
  });
});

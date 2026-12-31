import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/features/capture/actions", () => ({
  getCaptureAction: vi.fn(),
  listCapturesAction: vi.fn(),
}));

import { CaptureEmptyState } from "@/features/capture/capture-empty-state";
import { CaptureListSkeleton } from "@/features/capture/capture-list-skeleton";
import { CapturePageFrame } from "@/features/capture/capture-page-frame";
import { CaptureComposerView } from "@/features/capture/capture-composer-view";
import { CaptureList } from "@/features/capture/capture-list";
import { CaptureListPager } from "@/features/capture/capture-list-pager";

describe("Capture presentation", () => {
  it("renders the mobile composer with an accessible field error", () => {
    const html = renderToStaticMarkup(
      <CaptureComposerView
        defaultValue="牛乳を買う"
        fieldError="入力内容を確認してください"
      />,
    );

    expect(html).toContain("何を残しますか");
    expect(html).toContain('name="rawText"');
    // 入力は、枠(line)で縁取る浮いた面。影は使わない
    expect(html).toContain("border-line");
    expect(html).not.toMatch(/shadow-(\[|xs|sm|md|lg|xl)/);
    expect(html).toContain('aria-invalid="true"');
    expect(html).toContain("入力内容を確認してください");
    // 送るボタンは、文字ではなく、アイコン(上向きの矢印)。名前は aria-label で伝える
    expect(html).toContain('aria-label="記録する"');
    expect(html).toContain("lucide-arrow-up");
    expect(html).not.toContain(">記録する<");
  });

  it("shows the send icon only when there is text to send", () => {
    const empty = renderToStaticMarkup(<CaptureComposerView />);
    const filled = renderToStaticMarkup(
      <CaptureComposerView defaultValue="牛乳を買う" />,
    );

    expect(empty).not.toContain('aria-label="記録する"');
    expect(filled).toContain('aria-label="記録する"');
  });

  it("shows a spinner and a pending name while sending", () => {
    const html = renderToStaticMarkup(
      <CaptureComposerView defaultValue="牛乳を買う" pending />,
    );

    expect(html).toContain('aria-label="記録しています"');
    expect(html).toContain("animate-spin");
    expect(html).toContain("disabled");
  });

  it("renders captures as a time-led list and escapes raw text", () => {
    const html = renderToStaticMarkup(
      <CaptureList
        items={[
          {
            id: "capture-1",
            href: "/captures/capture-1",
            timeLabel: "14:02",
            dateTime: "2026-10-02T05:02:00Z",
            rawText: "<script>alert('xss')</script>",
            status: "completed",
          },
        ]}
      />,
    );

    expect(html).toContain("<time");
    expect(html).toContain("14:02");
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
    expect(html).not.toContain("記録中");
    expect(html).not.toContain("記録に失敗");
  });

  it.each([
    ["pending", "記録中"],
    ["processing", "記録中"],
    ["failed", "記録に失敗"],
    ["on_hold", "来月 1 日に整理"],
  ] as const)("shows Japanese status copy for %s captures", (status, copy) => {
    const html = renderToStaticMarkup(
      <CaptureList
        items={[
          {
            id: "capture-1",
            href: "/captures/capture-1",
            timeLabel: "14:02",
            dateTime: "2026-10-02T05:02:00Z",
            rawText: "牛乳を買う",
            status,
          },
        ]}
      />,
    );

    expect(html).toContain(copy);
    expect(html).not.toContain(status);
  });

  it("renders a directional empty state", () => {
    const html = renderToStaticMarkup(<CaptureEmptyState />);

    expect(html).toContain("ひとこと残すと、ここに並ぶ");
    expect(html).not.toContain("最初の一文を書いてください");
  });

  it("renders an accessible list loading state", () => {
    const html = renderToStaticMarkup(<CaptureListSkeleton />);

    expect(html).toContain('aria-busy="true"');
    expect(html).toContain("記録を読み込んでいます");
  });

  it("renders the load-more control only when another page exists", () => {
    const item = {
      id: "capture-1",
      href: "/captures/capture-1",
      timeLabel: "14:02",
      dateTime: "2026-10-02T05:02:00Z",
      rawText: "牛乳を買う",
      status: "completed",
    };
    const withNextPage = renderToStaticMarkup(
      <CaptureListPager
        initialItems={[item]}
        initialNextCursor="next-cursor"
        initialHasNextPage
      />,
    );
    const lastPage = renderToStaticMarkup(
      <CaptureListPager
        initialItems={[item]}
        initialNextCursor={null}
        initialHasNextPage={false}
      />,
    );

    expect(withNextPage).toContain("牛乳を買う");
    expect(withNextPage).toContain("さらに表示");
    expect(lastPage).not.toContain("さらに表示");
  });

  it("keeps the composer in a distinct bottom region", () => {
    const html = renderToStaticMarkup(
      <CapturePageFrame
        dateLabel="10月2日 木"
        composer={<div>composer</div>}
        search={<div>search</div>}
      >
        <div>timeline</div>
      </CapturePageFrame>,
    );

    expect(html).toContain("10月2日 木");
    expect(html).toContain('data-slot="capture-composer-region"');
    expect(html).toContain("search");
  });

  it("uses the theme colors and no card shadow in the capture screens", () => {
    const item = {
      id: "capture-1",
      href: "/captures/capture-1",
      timeLabel: "14:02",
      dateTime: "2026-10-02T05:02:00Z",
      rawText: "牛乳を買う",
      status: "processing",
    };
    const views = [
      renderToStaticMarkup(<CaptureList items={[item]} />),
      renderToStaticMarkup(<CaptureComposerView />),
      renderToStaticMarkup(<CaptureEmptyState />),
      renderToStaticMarkup(<CaptureListSkeleton />),
      renderToStaticMarkup(
        <CaptureListPager
          initialItems={[item]}
          initialNextCursor="next"
          initialHasNextPage
        />,
      ),
      renderToStaticMarkup(
        <CapturePageFrame
          dateLabel="10月2日 木"
          composer={<div>composer</div>}
          search={<div>search</div>}
        >
          <div>timeline</div>
        </CapturePageFrame>,
      ),
    ];

    for (const html of views) {
      expect(html).not.toMatch(/#[0-9a-fA-F]{6}/);
      expect(html).not.toMatch(/shadow-(\[|xs|sm|md|lg|xl)/);
    }
  });

  it("draws the timeline as a thread with nodes and a mincho time", () => {
    const html = renderToStaticMarkup(
      <CaptureList
        items={[
          {
            id: "capture-1",
            href: "/captures/capture-1",
            timeLabel: "14:02",
            dateTime: "2026-10-02T05:02:00Z",
            rawText: "牛乳を買う",
            status: "completed",
          },
        ]}
      />,
    );

    expect(html).toContain("bg-thread");
    expect(html).toContain("bg-primary");
    expect(html).toContain("font-heading");
  });

  it("shows a processing capture's status in the primary color", () => {
    const html = renderToStaticMarkup(
      <CaptureList
        items={[
          {
            id: "capture-1",
            href: "/captures/capture-1",
            timeLabel: "14:02",
            dateTime: "2026-10-02T05:02:00Z",
            rawText: "牛乳を買う",
            status: "processing",
          },
        ]}
      />,
    );

    expect(html).toMatch(/text-primary[^>]*>記録中</);
  });
});

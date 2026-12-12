import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ErrorNotice } from "@/components/app/error-notice";

describe("ErrorNotice", () => {
  it("shows an alert with an icon and one sentence", () => {
    const html = renderToStaticMarkup(
      <ErrorNotice message="通信に失敗しました" />,
    );

    expect(html).toContain('role="alert"');
    expect(html).toContain("通信に失敗しました");
    expect(html).toContain("lucide-circle-alert");
    expect(html).toContain("text-primary");
  });

  it("shows the next action and the request id when given", () => {
    const html = renderToStaticMarkup(
      <ErrorNotice
        message="問題が発生しました"
        action={<a href="/today">今日へ戻る</a>}
        requestId="req-1"
      />,
    );

    expect(html).toContain("今日へ戻る");
    expect(html).toContain("参照 ID: req-1");
  });

  it("has no request id line without one, and no red frame or heading", () => {
    const html = renderToStaticMarkup(<ErrorNotice message="x" />);

    expect(html).not.toContain("参照 ID");
    expect(html).not.toContain("destructive");
    expect(html).not.toContain("<h");
    expect(html).not.toMatch(/#[0-9a-fA-F]{6}/);
  });
});

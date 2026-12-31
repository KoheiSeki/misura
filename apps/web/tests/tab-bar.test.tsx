import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TabBarView } from "@/components/app/tab-bar-view";
import { ROUTES } from "@/lib/routes";

describe("TabBarView", () => {
  it("shows the five tabs in order and disables chat", () => {
    const html = renderToStaticMarkup(<TabBarView current="captures" />);
    const labels = ["今日", "記録", "チャット", "ビュー", "設定"];
    const positions = labels.map((label) => html.indexOf(label));

    expect(positions.every((position) => position >= 0)).toBe(true);
    expect([...positions].sort((a, b) => a - b)).toEqual(positions);
    // チャットだけ、リンクではなく、非活性。リンクは、残りの 4 つ
    expect(html.match(/aria-disabled="true"/g)).toHaveLength(1);
    expect(html.match(/<a /g)).toHaveLength(4);
  });

  it("marks the current tab", () => {
    const html = renderToStaticMarkup(<TabBarView current="captures" />);

    expect(html.match(/aria-current="page"/g)).toHaveLength(1);
    expect(html).toContain(`href="${ROUTES.captures}"`);
  });

  it("marks no tab when the screen belongs to none", () => {
    const html = renderToStaticMarkup(<TabBarView current={null} />);

    expect(html).not.toContain("aria-current");
  });

  it("keeps the disabled tab out of the tab order", () => {
    const html = renderToStaticMarkup(<TabBarView current="today" />);
    const disabled = html.match(/<[^>]*aria-disabled="true"[^>]*>/)?.[0] ?? "";

    expect(disabled).not.toContain("href");
    expect(disabled).not.toContain("tabindex");
  });
});

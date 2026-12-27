import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CaptureDetailEditorView } from "@/features/capture/capture-detail-editor-view";

const base = { defaultValue: "牛乳", timeLabel: "12月28日 00:23" };
const noop = { type: "button" as const };
const thread = [
  { position: 1, role: "assistant", body: "買いますか。", timeLabel: "00:23" },
  { position: 2, role: "user", body: "買う", timeLabel: "00:41" },
];

function render(props: Partial<Parameters<typeof CaptureDetailEditorView>[0]>) {
  return renderToStaticMarkup(<CaptureDetailEditorView {...base} {...props} />);
}

describe("CaptureDetailEditorView thread", () => {
  it("shows the exchange under やり取り, in order, with who and when", () => {
    const html = render({ messages: thread });

    expect(html).toContain("やり取り");
    expect(html).toContain("<ol");
    expect(html.match(/<li/g)).toHaveLength(2);
    expect(html.indexOf("Misura")).toBeLessThan(html.indexOf("あなた"));
    expect(html.indexOf("買いますか。")).toBeLessThan(html.indexOf("買う"));
    expect(html).toContain("00:23");
    expect(html).toContain("00:41");
  });

  it("shows the question once when the thread already holds it", () => {
    const html = render({
      messages: thread,
      clarificationText: "買いますか。",
    });

    expect(html.match(/買いますか。/g)).toHaveLength(1);
  });

  it("keeps the plain clarification when there is no thread yet", () => {
    const html = render({
      messages: [],
      clarificationText: "それはいつ買いますか？",
    });

    expect(html).toContain("それはいつ買いますか？");
    expect(html).not.toContain("やり取り");
    expect(html).not.toContain("<ol");
  });

  it("escapes the body of a message", () => {
    const html = render({
      messages: [
        {
          position: 1,
          role: "user",
          body: "<script>alert(1)</script>",
          timeLabel: "00:41",
        },
      ],
    });

    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
  });

  it("shows the thread and the pickup together once the answer settled the route", () => {
    const html = render({
      messages: thread,
      scenarioSummary: "買い物の牛乳",
      acceptButtonProps: noop,
    });

    expect(html).toContain("やり取り");
    expect(html).toContain("ピックアップ");
    expect(html).toContain("買い物の牛乳");
    expect(html).toContain("追加する");
    expect(html).not.toContain("<textarea");
  });
});

describe("CaptureDetailEditorView reply form", () => {
  const form = { action: () => undefined };

  it("shows a field for the reply with 送る while a question is waiting", () => {
    const html = render({
      messages: [thread[0]],
      canReply: true,
      replyFormProps: form,
      statusMessage: "聞き返し",
    });

    expect(html).toContain("聞き返し");
    expect(html).toContain("<textarea");
    expect(html).toContain('name="body"');
    expect(html).toContain('maxLength="500"');
    expect(html).toContain("返信を書く");
    expect(html).toContain("送る");
  });

  it("does not show the reply field unless a question is waiting", () => {
    const html = render({ messages: thread, canReply: false });

    expect(html).not.toContain("<textarea");
    expect(html).not.toContain("返信を書く");
    expect(html).not.toContain("送る");
  });

  it("shows a sending state and disables the button while sending", () => {
    const html = render({
      messages: [thread[0]],
      canReply: true,
      replyFormProps: form,
      replyPending: true,
    });

    expect(html).toContain("送っています");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>送っています/);
  });

  it("shows a reply failure as an alert near the field", () => {
    const html = render({
      messages: [thread[0]],
      canReply: true,
      replyFormProps: form,
      replyError: "いまは返信できません。記録を開き直してください。",
    });

    expect(html).toContain('role="alert"');
    expect(html).toContain("いまは返信できません。記録を開き直してください。");
  });
});

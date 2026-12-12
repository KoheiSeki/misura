import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CaptureDetailEditorView } from "@/features/capture/capture-detail-editor-view";

const base = { defaultValue: "牛乳を買う", timeLabel: "10月2日 14:02" };
const noop = { type: "button" as const };

function render(props: Partial<Parameters<typeof CaptureDetailEditorView>[0]>) {
  return renderToStaticMarkup(<CaptureDetailEditorView {...base} {...props} />);
}

describe("CaptureDetailEditorView", () => {
  it("shows a back link, the time in mincho and the body as plain text", () => {
    const html = render({});

    expect(html).toContain('href="/captures"');
    expect(html).toContain("記録");
    expect(html).toContain("10月2日 14:02");
    expect(html).toContain("font-heading");
    expect(html).toContain("牛乳を買う");
    expect(html).not.toContain("<textarea");
    expect(html).not.toContain("<form");
  });

  it("escapes the body", () => {
    const html = render({ defaultValue: "<script>alert(1)</script>" });

    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
  });

  it("shows the pencil only when the body can be edited", () => {
    const editable = render({ editable: true, editButtonProps: noop });
    const locked = render({ editable: false });

    expect(editable).toContain('aria-label="本文を編集"');
    expect(editable).toContain("lucide-pencil");
    expect(locked).not.toContain('aria-label="本文を編集"');
  });

  it("opens the body into a field with 閉じる and 保存 side by side while editing", () => {
    const html = render({
      editing: true,
      closeEditButtonProps: noop,
      updateFormProps: {},
    });

    expect(html).toContain("<textarea");
    expect(html).toContain('name="rawText"');
    expect(html).toContain("保存すると、記録し直す");
    expect(html).toContain("閉じる");
    expect(html).toContain(">保存<");
    // 「保存すると、記録し直す」の補足とは別に、ボタンの文字は「保存」だけ
    expect(html).not.toContain(">保存する<");
    expect(html).not.toContain('aria-label="本文を編集"');
  });

  it("keeps what was typed visible and shows the field error under the field", () => {
    const html = render({
      editing: true,
      defaultValue: "入力した内容",
      fieldError: "入力内容を確認して、もう一度お試しください",
      updateFormProps: {},
    });

    expect(html).toContain("入力した内容");
    expect(html).toContain('aria-invalid="true"');
    // エラーの欄の枠は、赤ではなく、濃い色(Ink)
    expect(html).toContain("aria-invalid:border-ink");
    expect(html).toContain("入力内容を確認して、もう一度お試しください");
    expect(html).toContain('role="alert"');
  });

  it("shows a saving state on the save button", () => {
    const html = render({
      editing: true,
      updatePending: true,
      updateFormProps: {},
    });

    expect(html).toContain("保存しています");
    expect(html).toContain("disabled");
  });

  it("shows the new status words and the retry action", () => {
    const processing = render({ statusMessage: "記録中" });
    const failed = render({
      statusMessage: "記録に失敗",
      retryButtonProps: noop,
    });

    expect(processing).toContain("記録中");
    expect(failed).toContain("記録に失敗");
    expect(failed).toContain("もう一度記録する");
    for (const old of ["整えています", "やり直せます", "もう一度整える"]) {
      expect(processing + failed).not.toContain(old);
    }
  });

  it("shows a clarification instead of the pickup", () => {
    const html = render({
      clarificationText: "それはいつ買いますか？",
      scenarioSummary: "買い物の牛乳",
      acceptButtonProps: noop,
    });

    expect(html).toContain("それはいつ買いますか？");
    expect(html).not.toContain("ピックアップ");
    expect(html).not.toContain("追加する");
  });

  it("shows a proposed pickup in a dashed box with the add button", () => {
    const html = render({
      scenarioSummary: "ランチ 1,200円",
      acceptButtonProps: noop,
    });

    expect(html).toContain("ピックアップ");
    expect(html).toContain("ランチ 1,200円");
    expect(html).toContain("border-dashed");
    expect(html).toContain("追加する");
    expect(html).not.toContain("追加しました");
  });

  it("shows an accepted pickup with its status and a link to where it went", () => {
    const html = render({ scenarioSummary: "牛乳", scenarioAccepted: true });

    expect(html).toContain("追加しました");
    expect(html).not.toContain("追加する");
    expect(html).toContain("反映先");
    expect(html).toContain('href="/today"');
  });

  it("shows a done pickup as 完了 with 取り消す", () => {
    const html = render({
      scenarioSummary: "牛乳",
      scenarioAccepted: true,
      scenarioDone: true,
      undoDoneButtonProps: noop,
    });

    expect(html).toContain("完了");
    expect(html).toContain("取り消す");
    expect(html).not.toContain("完了済み");
    expect(html).not.toContain("未完了に戻す");
  });

  it("does not show the done label or the undo button for an open pickup", () => {
    const html = render({
      scenarioSummary: "牛乳",
      undoDoneButtonProps: noop,
    });

    expect(html).not.toContain("取り消す");
    expect(html).not.toContain(">完了<");
  });

  it("shows accept and undo failures beside their buttons", () => {
    const accept = render({
      scenarioSummary: "牛乳",
      acceptButtonProps: noop,
      acceptError: "追加できませんでした。",
    });
    const undo = render({
      scenarioSummary: "牛乳",
      scenarioDone: true,
      undoDoneButtonProps: noop,
      undoDoneError: "取り消せませんでした。",
    });

    expect(accept).toContain("追加できませんでした。");
    expect(undo).toContain("取り消せませんでした。");
  });

  it("puts a quiet 削除 text button right under the content", () => {
    const html = render({ deleteButtonProps: noop });

    expect(html).toContain(">削除<");
    expect(html).toContain("text-dusk");
    expect(html).not.toContain("削除する");
    expect(html).not.toContain("destructive");
  });

  it("shows a delete failure beside the delete button", () => {
    const html = render({
      deleteButtonProps: noop,
      errorMessage: "削除に失敗しました。",
    });

    expect(html).toContain("削除に失敗しました。");
    expect(html).toContain('id="capture-detail-delete-error"');
    expect(html).toContain('aria-describedby="capture-detail-delete-error"');
  });

  it("uses the theme colors only", () => {
    const html = render({
      editable: true,
      editButtonProps: noop,
      scenarioSummary: "牛乳",
      acceptButtonProps: noop,
      deleteButtonProps: noop,
      statusMessage: "記録に失敗",
      retryButtonProps: noop,
    });

    expect(html).not.toMatch(/#[0-9a-fA-F]{6}/);
  });
});

export function isCaptureProcessing(status: string): boolean {
  return status === "pending" || status === "processing";
}

/**
 * 記録の状態を、一覧と詳細に出す短い言葉にする。
 *
 * 状態の文は、体言止めにする(説明調にしないため)。完了した記録には、何も出さない。
 *
 * @param status - 記録の状態。
 * @returns 処理中は「記録中」、失敗は「記録に失敗」、AI の月の上限で止めた記録は
 *   「来月 1 日に整理」。それ以外は `undefined`。
 */
export function captureStatusMessage(status: string): string | undefined {
  if (isCaptureProcessing(status)) {
    return "記録中";
  }
  if (status === "failed") {
    return "記録に失敗";
  }
  if (status === "on_hold") {
    return "来月 1 日に整理";
  }
  return undefined;
}

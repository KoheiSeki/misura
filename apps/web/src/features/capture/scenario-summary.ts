import type { ScenarioResponse } from "@misura/api-client";

import { formatJstDueWithWeekday } from "@/lib/date-time";

/**
 * ピックアップの内容を、1 行の文にする。
 *
 * 期限は、書かれた言葉ではなく、計算した日時で出す。AI の読み違いに、追加する前に
 * 気づけるようにするため。
 *
 * @param scenario - 記録から作った提案。
 * @returns 題に、あれば金額と期限を、空白でつないだ文。
 */
export function scenarioSummary(scenario: ScenarioResponse): string {
  const parts = [scenario.title];
  if (scenario.amount != null) {
    parts.push(`${scenario.amount.toLocaleString("ja-JP")}円`);
  }
  if (scenario.dueAt) {
    parts.push(formatJstDueWithWeekday(scenario.dueAt));
  }
  return parts.join(" ");
}

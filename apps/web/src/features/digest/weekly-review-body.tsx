import type { ReactNode } from "react";

import type { WeeklyReviewContent } from "./digest-content";
import { UnreadableContent } from "./unreadable-content";

/**
 * 週次レビューの要約と集計を出す。
 *
 * 要約は読み物なので、見出しと同じ明朝で、行間を広めに組む。集計は、その下に
 * 静かな 1 行で添える。
 *
 * @param props.content - 読めた中身。形を読めなかったときは null。
 */
export function WeeklyReviewBody({
  content,
}: {
  content: WeeklyReviewContent | null;
}): ReactNode {
  if (content === null) {
    return <UnreadableContent />;
  }

  const { stats } = content;

  return (
    <div className="py-1">
      <p className="max-w-[34em] text-[1.0625rem] leading-8 text-ink font-heading">
        {content.summary}
      </p>
      <ul
        className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-sm leading-6 text-dusk"
        aria-label="先週の集計"
      >
        <li>{`記録 ${stats.capturedCount} 件`}</li>
        <li>{`完了 ${stats.doneCount} 件`}</li>
        <li>{`未完了 ${stats.openCount} 件`}</li>
        <li>{`期限超過 ${stats.overdueCount} 件`}</li>
      </ul>
    </div>
  );
}

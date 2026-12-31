import type { ReactNode } from "react";
import Link from "next/link";

import { formatJstDueLabel } from "@/lib/date-time";

import type { DailyDigestContent } from "./digest-content";
import { UnreadableContent } from "./unreadable-content";

/**
 * 朝のダイジェストの件数と、今日やることの上位を、糸と節で出す。
 *
 * 件数は 1 行の文にして、数字を飾らない。緊急度の色分けはしない(仕様)。
 *
 * @param props.content - 読めた中身。形を読めなかったときは null。
 */
export function DailyDigestBody({
  content,
}: {
  content: DailyDigestContent | null;
}): ReactNode {
  if (content === null) {
    return <UnreadableContent />;
  }

  const { items } = content;

  return (
    <div>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm leading-6 text-dusk">
        <span>{`期限が過ぎた ${content.overdueCount} 件`}</span>
        <span>{`今日が期限 ${content.dueTodayCount} 件`}</span>
        <span>{`昨日 ${content.doneYesterdayCount} 件完了`}</span>
      </p>

      {items.length === 0 ? (
        <p className="mt-3 text-sm leading-6 text-dusk">
          今日やることはありません。
        </p>
      ) : (
        <ul className="relative mt-2" aria-label="今日やることの上位">
          {items.map((item, index) => {
            const threadClass =
              items.length === 1
                ? "hidden"
                : index === 0
                  ? "top-6 bottom-0"
                  : index === items.length - 1
                    ? "top-0 h-6"
                    : "top-0 bottom-0";
            return (
              <li key={item.captureId} className="relative">
                <span
                  aria-hidden="true"
                  className={`absolute left-[0.53rem] w-px bg-thread ${threadClass}`}
                />
                <Link
                  href={`/captures/${item.captureId}`}
                  className="group grid grid-cols-[1.15rem_4.6rem_minmax(0,1fr)] items-start gap-3 py-3 text-ink no-underline outline-none"
                >
                  <span
                    aria-hidden="true"
                    className="relative z-10 mt-1.5 size-2 justify-self-center rounded-full bg-primary ring-4 ring-field transition-transform group-hover:scale-125 motion-reduce:transition-none"
                  />
                  {item.dueAt ? (
                    <time
                      dateTime={item.dueAt}
                      className="pt-0.5 text-sm font-medium tabular-nums text-dusk"
                    >
                      {formatJstDueLabel(item.dueAt)}
                    </time>
                  ) : (
                    <span className="pt-0.5 text-sm text-dusk">期限なし</span>
                  )}
                  <span className="line-clamp-2 text-[1.0625rem] leading-7 group-hover:text-primary group-focus-visible:rounded-md group-focus-visible:ring-2 group-focus-visible:ring-primary">
                    {item.title}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

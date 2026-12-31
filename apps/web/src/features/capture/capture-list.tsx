import Link from "next/link";

import {
  captureStatusMessage,
  isCaptureProcessing,
} from "./capture-processing-status";

export type CaptureListItemView = {
  id: string;
  href: string;
  rawText: string;
  status: string;
  timeLabel: string;
  dateTime: string;
  dateLabel?: string;
};

type CaptureListProps = {
  items: readonly CaptureListItemView[];
};

/**
 * 記録のタイムライン。糸(縦の線)の上に、1 件ごとの節(点)を置く。
 *
 * 時刻は明朝で組む。処理中、失敗、上限での停止は、補足の短い言葉で出す
 * (処理中だけ Primary)。
 *
 * @param props.items - 表示する記録。
 */
export function CaptureList({ items }: CaptureListProps) {
  return (
    <ul className="relative" aria-label="記録の一覧">
      {items.map((item) => {
        const statusMessage = captureStatusMessage(item.status);
        return (
          <li key={item.id} className="relative">
            {item.dateLabel ? (
              <p className="pb-2 pt-6 text-xs tracking-[0.08em] text-dusk">
                {item.dateLabel}
              </p>
            ) : null}
            <span
              aria-hidden="true"
              className="absolute bottom-0 left-[0.42rem] top-0 w-px bg-thread"
            />
            <Link
              href={item.href}
              className="group grid min-h-16 grid-cols-[1.15rem_3.4rem_minmax(0,1fr)] items-start gap-3 py-4 text-ink no-underline outline-none"
            >
              <span
                aria-hidden="true"
                className="relative z-10 mt-1.5 size-2.5 justify-self-center rounded-full bg-primary ring-4 ring-field"
              />
              <time
                dateTime={item.dateTime}
                className="pt-0.5 font-heading text-sm tabular-nums text-dusk"
              >
                {item.timeLabel}
              </time>
              <span>
                <span className="line-clamp-2 text-[1.0625rem] leading-7 group-hover:text-primary group-focus-visible:rounded-md group-focus-visible:ring-2 group-focus-visible:ring-primary">
                  {item.rawText}
                </span>
                {statusMessage ? (
                  <span
                    className={`mt-1 block text-[13px] ${isCaptureProcessing(item.status) ? "text-primary" : "text-dusk"}`}
                    aria-live="polite"
                  >
                    {statusMessage}
                  </span>
                ) : null}
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

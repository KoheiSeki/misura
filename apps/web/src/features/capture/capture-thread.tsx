import type { CaptureMessageResponse } from "@misura/api-client";
import type { ReactNode } from "react";

import { SectionHeading } from "./capture-detail-ui";

/** やり取りの 1 件を、画面に出す形にしたもの。 */
export type CaptureThreadMessageView = {
  /** 記録の中での順番。1 から始まり、`key` にも使う。 */
  position: number;
  /** 話し手。`assistant` は Misura の聞き返し、`user` は利用者の返信。 */
  role: CaptureMessageResponse["role"];
  body: string;
  /** 送った時刻の表示(例 `00:23`)。 */
  timeLabel: string;
};

const SPEAKER_LABELS: Record<CaptureMessageResponse["role"], string> = {
  assistant: "Misura",
  user: "あなた",
};

const SPEAKER_DOTS: Record<CaptureMessageResponse["role"], string> = {
  assistant: "bg-thread",
  user: "bg-primary",
};

/**
 * 記録のやり取り(聞き返しと返信)を、話し手と時刻を添えて、古い順に並べる。
 *
 * 記録の一覧と同じ、糸(縦の線)と節(丸)でつなぐ。節の色は、Misura が糸の色、
 * 自分の返信が Primary。色だけに頼らないよう、話し手の名前も出す。
 *
 * やり取りが 1 件以上あれば、聞き返し文の段落は出さない。やり取りの最後が、同じ
 * 聞き返しなので、同じ文が 2 回出ないようにするため。やり取りが空で聞き返し文だけが
 * あるとき(やり取りを読めなかったときなど)は、今までどおり段落で出す。
 *
 * @param props.messages - 古い順のやり取り。
 * @param props.clarificationText - 返信を待っている聞き返し文。無ければ null か undefined。
 * @returns 出すものが無ければ null。
 */
export function CaptureThread({
  messages,
  clarificationText,
}: {
  messages: CaptureThreadMessageView[];
  clarificationText?: string | null;
}): ReactNode {
  if (messages.length === 0) {
    return clarificationText ? (
      <p className="mt-8 text-sm leading-6 text-dusk">{clarificationText}</p>
    ) : null;
  }

  return (
    <section className="mt-8">
      <SectionHeading>やり取り</SectionHeading>
      <ol className="mt-4">
        {messages.map((message) => (
          <li
            key={message.position}
            className="group relative grid gap-1 pb-5 pl-7 last:pb-0"
          >
            {/* 糸。最初の節から、最後の節までをつなぐ */}
            <span
              aria-hidden="true"
              className="absolute bottom-0 left-[0.42rem] top-0 w-px bg-thread group-first:top-2.5 group-last:bottom-auto group-last:h-2.5 group-only:hidden"
            />
            <span
              aria-hidden="true"
              className={`absolute left-[0.14rem] top-[0.3rem] size-2.5 rounded-full ring-4 ring-field ${SPEAKER_DOTS[message.role]}`}
            />
            <p className="flex items-baseline gap-2">
              <span className="font-heading text-[13px] text-ink">
                {SPEAKER_LABELS[message.role]}
              </span>
              <span className="text-[11px] tabular-nums text-dusk">
                {message.timeLabel}
              </span>
            </p>
            <p className="whitespace-pre-wrap break-words text-[15px] leading-7 text-ink">
              {message.body}
            </p>
          </li>
        ))}
      </ol>
    </section>
  );
}

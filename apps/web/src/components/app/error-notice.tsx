import type { ReactNode } from "react";
import { CircleAlert } from "lucide-react";

type ErrorNoticeProps = {
  message: string;
  action?: ReactNode;
  requestId?: string;
};

/**
 * エラーの表示。`circle-alert` のアイコンと、何が起きたかの 1 文を出す。
 *
 * 赤の警告の枠や、見出しと本文の 2 段は使わない。地(Field)の上に直接置く。次の行動は、
 * 任意で、文のすぐ下に 1 つだけ出す(文字のボタンか、リンク)。参照 ID は、サーバー側の
 * 障害のときだけ、小さく(11.5px、Dusk)添える。
 *
 * @param props.message - 何が起きたかの 1 文。
 * @param props.action - 次の行動(ボタンかリンク)。
 * @param props.requestId - 問い合わせのための参照 ID。
 */
export function ErrorNotice({
  message,
  action,
  requestId,
}: ErrorNoticeProps): ReactNode {
  return (
    <div role="alert" className="grid gap-2 py-4 text-ink">
      <p className="flex items-start gap-2 text-sm leading-6">
        <CircleAlert
          size={18}
          strokeWidth={1.5}
          aria-hidden="true"
          className="mt-0.5 shrink-0 text-primary"
        />
        {message}
      </p>
      {action ? <div className="pl-[26px] text-sm">{action}</div> : null}
      {requestId ? (
        <p className="pl-[26px] text-[11.5px] text-dusk">
          参照 ID: {requestId}
        </p>
      ) : null}
    </div>
  );
}

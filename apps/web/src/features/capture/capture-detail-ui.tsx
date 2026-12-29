import type { ReactNode } from "react";
import { CircleAlert } from "lucide-react";

/** 記録の詳細で、文字だけのボタンに使う見た目。押せないときは薄くする。 */
export const TEXT_BUTTON =
  "text-sm text-primary underline-offset-4 outline-none hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50";

/**
 * 操作のすぐ近くに出す、失敗の 1 文。
 *
 * 画面の上にまとめず、失敗した操作の近くに出す。どの操作が失敗したかを、読まずに
 * 分かるようにするため。`role="alert"` で、読み上げにもすぐ伝える。
 *
 * @param props.id - 欄やボタンの `aria-describedby` から指すための id。
 * @param props.children - 出す文。
 */
export function InlineError({
  id,
  children,
}: {
  id?: string;
  children: ReactNode;
}): ReactNode {
  return (
    <p
      id={id}
      role="alert"
      className="flex items-start gap-2 text-sm leading-6 text-ink"
    >
      <CircleAlert
        size={18}
        strokeWidth={1.5}
        aria-hidden="true"
        className="mt-0.5 shrink-0 text-primary"
      />
      {children}
    </p>
  );
}

/**
 * 記録の詳細の、区画の見出し(やり取り、ピックアップ、反映先など)。
 *
 * @param props.children - 見出しの文。
 */
export function SectionHeading({
  children,
}: {
  children: ReactNode;
}): ReactNode {
  return (
    <h2 className="border-b border-thread pb-2 font-heading text-lg leading-none">
      {children}
    </h2>
  );
}

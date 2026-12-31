import type { ReactNode } from "react";

/**
 * 割合を長さで表す横の棒。
 *
 * 長さが値で決まるので、SVG の属性で渡す。Tailwind のクラスでは、実行時の値を書けないため。
 * スクリーンリーダーには読ませないので、同じ値を文字でも出すこと。
 *
 * @param props.percent - 棒の長さ。0 から 100。
 * @param props.className - 余白や、枠の地の色のクラス。
 */
export function UsageBar({
  percent,
  className,
}: {
  percent: number;
  className: string;
}): ReactNode {
  return (
    <svg aria-hidden="true" className={`block h-2.5 w-full ${className}`}>
      <rect
        width={`${percent}%`}
        height="100%"
        rx="2"
        className="fill-primary"
      />
    </svg>
  );
}

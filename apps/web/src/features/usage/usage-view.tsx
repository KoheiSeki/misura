import type { ReactNode } from "react";
import type { MonthlyUsageResponse } from "@misura/api-client";

import { formatUsagePercent, usagePercent } from "./usage-percent";

const countFormatter = new Intl.NumberFormat("ja-JP");

// 日付だけの値なので、Date にせず、文字のまま読む。Date にすると、timezone で前の日になり得る
function formatPeriodStart(periodStart: string): string {
  const [, month, day] = periodStart.split("-").map(Number);
  return `${month}月${day}日`;
}

// 長さが値で決まるので、SVG の属性で渡す。Tailwind のクラスでは、実行時の値を書けないため
function UsageBar({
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

/**
 * 今月 AI を使った回数の表示。割合、上限との比の棒、回数、内訳を並べる。
 *
 * 内訳の棒は、いちばん多い項目を満杯にして、項目どうしを比べる。上限との比で描くと、
 * 使い始めの月は、どの棒も見えないほど短くなるため。棒は、同じ値が文字でも出ているので、
 * スクリーンリーダーには読ませない。
 *
 * @param props.usage - 今月の回数、内訳、上限。
 */
export function UsageView({
  usage,
}: {
  usage: MonthlyUsageResponse;
}): ReactNode {
  const items = [
    { label: "記録の整理", count: usage.captureCount },
    { label: "ダイジェスト", count: usage.digestCount },
    { label: "検索", count: usage.searchCount },
  ];
  const largest = Math.max(...items.map((item) => item.count));

  return (
    <>
      <p className="text-[13px] text-dusk">
        今月 / {formatPeriodStart(usage.periodStart)}から
      </p>
      <p className="mt-1 font-heading text-4xl leading-tight">
        {formatUsagePercent(usage.totalCount, usage.limit)}
      </p>
      <UsageBar
        percent={usagePercent(usage.totalCount, usage.limit)}
        className="mt-2 rounded-xs bg-thread"
      />
      <p className="mt-2 text-[13px] text-dusk">
        {countFormatter.format(usage.totalCount)} 回 / 上限{" "}
        {countFormatter.format(usage.limit)} 回
      </p>
      <h2 className="mt-8 border-b border-thread pb-1 font-heading text-lg">
        内訳
      </h2>
      <dl className="mt-3 grid gap-3">
        {items.map((item) => (
          <div key={item.label} className="flex items-center gap-3">
            <dt className="w-24 shrink-0 text-[13px]">{item.label}</dt>
            <dd className="flex flex-1 items-center gap-3">
              <UsageBar
                percent={usagePercent(item.count, largest)}
                className="flex-1"
              />
              <span className="w-14 text-right font-heading text-[15px]">
                {countFormatter.format(item.count)}
              </span>
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}

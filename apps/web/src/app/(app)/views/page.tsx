import type { ReactNode } from "react";
import { LayoutList, Newspaper, Plus } from "lucide-react";
import { redirect } from "next/navigation";

import { NavRow } from "@/components/app/nav-row";
import { listDigestReportsFromApi } from "@/lib/api/digest";
import { requireUser } from "@/lib/auth/require-user";
import { formatDateKey, formatJstDateKey } from "@/lib/date-time";
import { ROUTES } from "@/lib/routes";

/**
 * ダイジェストの行の補足。最新のレポートの日付から決める。
 *
 * 今日の朝のものは「今朝 7:00 更新」、それより前のものは日付つき。まだ 1 件も
 * 無いときは、いつ届くかを伝える。
 *
 * @param periodStart - 最新のレポートの期間の日付(YYYY-MM-DD)。無ければ `undefined`。
 */
function digestSub(periodStart: string | undefined): string {
  if (periodStart === undefined) {
    return "明日の朝 7:00 から";
  }
  if (periodStart === formatJstDateKey(new Date())) {
    return "今朝 7:00 更新";
  }
  return `${formatDateKey(periodStart)} 7:00 更新`;
}

/**
 * ビューの一覧の画面。見出しは置かない(タブで画面の名前が分かる)。
 *
 * 最初から入っているダイジェストは、ダイジェストの画面へのリンク。ニュースと
 * 「新しいビューを作る」は、まだ作っていないので、押せない行にする(後者は、チャットが
 * できるまで、行き先が無い)。ダイジェストの最新の日付を読めなかったときも、行は
 * 残し、補足だけを出さない。
 */
export default async function ViewsPage(): Promise<ReactNode> {
  await requireUser();
  const result = await listDigestReportsFromApi({ kind: "daily", limit: 1 });
  if (!result.ok && result.error.kind === "unauthenticated") {
    redirect(ROUTES.login);
  }
  const sub = result.ok ? digestSub(result.data[0]?.periodStart) : undefined;

  return (
    <section className="mx-auto w-full max-w-2xl px-5 pb-32 pt-4 sm:px-8">
      <div className="divide-y divide-thread">
        <NavRow
          label="ダイジェスト"
          sub={sub}
          icon={LayoutList}
          href={ROUTES.digest}
        />
        <NavRow label="ニュース" sub="興味を足すと、届く" icon={Newspaper} />
        <NavRow label="新しいビューを作る" icon={Plus} />
      </div>
    </section>
  );
}

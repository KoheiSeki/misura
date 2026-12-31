import type { ReactNode } from "react";
import {
  Bell,
  Brain,
  Gauge,
  Info,
  Repeat,
  Trash2,
  UserRound,
} from "lucide-react";

import { NavRow } from "@/components/app/nav-row";
import { SignOutRow } from "@/components/app/sign-out-row";
import { formatUsagePercent } from "@/features/usage/usage-percent";
import { getMonthlyUsageFromApi } from "@/lib/api/usage";
import { requireUser } from "@/lib/auth/require-user";
import { ROUTES } from "@/lib/routes";

/**
 * 設定の一覧の画面。見出しは置かず(タブで画面の名前が分かる)、1 つの一覧に、
 * 重要な順に 7 つの行を並べる。
 *
 * まだ作っていない 4 つの行(記憶、自動実行、通知、削除したビュー)は、
 * 薄くして、押せない状態にする。行の位置を、できたあとも動かさないため。一覧の下に、
 * ログアウトの行を、離して置く。
 *
 * 使用量の行には、今月の割合を出す。読めないときは、割合だけを省く。補足の数字のために、
 * 設定とログアウトを使えなくしないため。
 */
export default async function SettingsPage(): Promise<ReactNode> {
  await requireUser();
  const usage = await getMonthlyUsageFromApi();

  return (
    <section className="mx-auto w-full max-w-2xl px-5 pb-32 pt-4 sm:px-8">
      <div className="divide-y divide-thread">
        <NavRow label="記憶" icon={Brain} />
        <NavRow label="自動実行" icon={Repeat} />
        <NavRow label="通知" icon={Bell} />
        <NavRow
          label="使用量"
          icon={Gauge}
          value={
            usage.ok
              ? `今月 ${formatUsagePercent(usage.data.totalCount, usage.data.limit)}`
              : undefined
          }
          href={ROUTES.usage}
        />
        <NavRow label="削除したビュー" icon={Trash2} />
        <NavRow label="アカウント" icon={UserRound} href={ROUTES.account} />
        <NavRow
          label="Misura について"
          icon={Info}
          value={process.env.NEXT_PUBLIC_APP_VERSION}
          href={ROUTES.about}
        />
      </div>
      <div className="mt-6 border-y border-thread">
        <SignOutRow />
      </div>
    </section>
  );
}

import Link from "next/link";

import { AppMark } from "@/components/app/app-mark";
import { ROUTES } from "@/lib/routes";

/**
 * ページが見つからないときの表示。画面の中央に、マーク、1 文、今日へ戻るリンクだけを置く。
 *
 * 「リンクが古い」のような説明は書かない(事実だけを伝える)。
 */
export default function NotFound() {
  return (
    <div className="grid min-h-[60svh] place-items-center">
      <div className="grid justify-items-center gap-4 text-center">
        <AppMark size={48} />
        <p className="text-[15px] text-ink">ページが見つかりません</p>
        <Link
          href={ROUTES.today}
          className="text-sm text-primary underline-offset-4 outline-none hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary"
        >
          今日へ戻る
        </Link>
      </div>
    </div>
  );
}

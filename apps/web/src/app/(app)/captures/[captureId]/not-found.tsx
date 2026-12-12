import Link from "next/link";

import { AppMark } from "@/components/app/app-mark";
import { ROUTES } from "@/lib/routes";

/**
 * 記録が見つからないときの表示。マーク、1 文、記録の一覧へ戻るリンクだけを置く。
 *
 * 削除された記録を開いたときの戻り先は、今日ではなく、記録の一覧にする。
 */
export default function CaptureNotFound() {
  return (
    <div className="grid min-h-[60svh] place-items-center px-5">
      <div className="grid justify-items-center gap-4 text-center">
        <AppMark size={48} />
        <p className="text-[15px] text-ink">記録が見つかりません</p>
        <Link
          href={ROUTES.captures}
          className="text-sm text-primary underline-offset-4 outline-none hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary"
        >
          記録へ戻る
        </Link>
      </div>
    </div>
  );
}

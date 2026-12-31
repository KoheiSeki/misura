"use client";

import { ErrorNotice } from "@/components/app/error-notice";
import { useReportError } from "@/lib/use-report-error";

/**
 * 画面全体が使えないときの、エラーの表示。画面の中央に、1 文と、読み直しの行動を出す。
 *
 * 一部の取得の失敗は、その場所に出す(`ApiErrorMessage`)。ここに来るのは、予期しない
 * 例外のときだけ。
 */
export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useReportError(error);

  return (
    <div className="grid min-h-[60svh] place-items-center">
      <div className="w-full max-w-sm">
        <ErrorNotice
          message="問題が発生しました。もう一度お試しください"
          action={
            <button
              type="button"
              onClick={reset}
              className="text-primary underline-offset-4 outline-none hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary"
            >
              もう一度読み込む
            </button>
          }
        />
      </div>
    </div>
  );
}

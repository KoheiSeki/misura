"use client";

import "./globals.css";
import { AppMark } from "@/components/app/app-mark";
import { useReportError } from "@/lib/use-report-error";

/**
 * 画面全体が壊れたときの、最後の表示。マーク、1 文、「もう一度読み込む」だけを出す。
 *
 * ルートのレイアウトも壊れている前提なので、自分で `<html>` と `<body>` を持つ。スタイルは、
 * Tailwind のクラスで当てる。`globals.css` を自分で読み込むので、テーマの色は効く(書体の
 * 読み込みは、レイアウトにあるので効かず、標準の書体になる)。
 */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useReportError(error);

  return (
    <html lang="ja">
      <body className="m-0">
        <main
          role="alert"
          className="grid min-h-svh place-items-center bg-field font-sans text-ink"
        >
          <div className="grid justify-items-center gap-4">
            <AppMark size={48} />
            <p className="m-0 text-[15px]">問題が発生しました</p>
            <button
              type="button"
              onClick={reset}
              className="cursor-pointer text-sm text-primary underline-offset-4 outline-none hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary"
            >
              もう一度読み込む
            </button>
          </div>
        </main>
      </body>
    </html>
  );
}

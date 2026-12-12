"use client";

import type { ReactNode } from "react";
import { useRouter } from "next/navigation";

/**
 * 「もう一度読み込む」の、文字のボタン。画面のサーバー側のデータを、読み直す。
 *
 * ページ全体を再読み込みせず、今の画面の取得だけをやり直す。入力中の内容を消さないため。
 */
export function ReloadButton(): ReactNode {
  const router = useRouter();
  return (
    <button
      type="button"
      onClick={() => router.refresh()}
      className="text-primary underline-offset-4 outline-none hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary"
    >
      もう一度読み込む
    </button>
  );
}

"use client";

import "./globals.css";
import { AppMark } from "@/components/app/app-mark";

// レイアウトが使えない(書体の読み込みも、テーマの変数も効かない)前提で、色と書体を直接指定する。
// 値は、テーマの Field、Ink、Primary、Dusk と同じ
const PAGE_STYLE = {
  minHeight: "100svh",
  display: "grid",
  placeItems: "center",
  background: "#EDF3FB",
  color: "#13202F",
  fontFamily: '"Noto Sans JP", system-ui, sans-serif',
} as const;

/**
 * 画面全体が壊れたときの、最後の表示。マーク、1 文、「もう一度読み込む」だけを出す。
 *
 * ルートのレイアウトも壊れている前提なので、自分で `<html>` と `<body>` を持つ。
 */
export default function GlobalError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="ja">
      <body style={{ margin: 0 }}>
        <main role="alert" style={PAGE_STYLE}>
          <div style={{ display: "grid", justifyItems: "center", gap: 16 }}>
            <AppMark size={48} />
            <p style={{ margin: 0, fontSize: 15 }}>問題が発生しました</p>
            <button
              type="button"
              onClick={reset}
              style={{
                background: "none",
                border: 0,
                padding: 0,
                color: "#2860C0",
                fontSize: 14,
                cursor: "pointer",
                font: "inherit",
              }}
            >
              もう一度読み込む
            </button>
          </div>
        </main>
      </body>
    </html>
  );
}

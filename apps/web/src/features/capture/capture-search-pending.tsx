import type { ReactNode } from "react";

/** 検索中にだけ出す。検索語を変えたとき fallback を出し直すため、呼び出し側で key を付ける。 */
export function CaptureSearchPending(): ReactNode {
  return (
    <p role="status" className="py-6 text-sm text-dusk">
      検索しています
    </p>
  );
}

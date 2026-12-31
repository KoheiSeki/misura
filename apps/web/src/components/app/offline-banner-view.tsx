import type { ReactNode } from "react";

/**
 * オフラインのときの、1 行の帯。Soft の地に、Dusk の文字で、「オフライン」とだけ出す。
 *
 * @param props.online - 今、つながっているか。つながっていれば、何も出さない。
 */
export function OfflineBannerView({ online }: { online: boolean }): ReactNode {
  if (online) {
    return null;
  }
  return (
    <div
      role="status"
      className="bg-soft px-5 py-1.5 text-center text-[13px] text-dusk"
    >
      オフライン
    </div>
  );
}

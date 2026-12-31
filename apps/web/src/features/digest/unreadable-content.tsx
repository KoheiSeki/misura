import type { ReactNode } from "react";

/** 形を読めなかった中身の代わりに出す一言。 */
export function UnreadableContent(): ReactNode {
  return <p className="py-2 text-sm text-dusk">中身を表示できませんでした。</p>;
}

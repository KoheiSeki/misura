import type { ReactNode } from "react";
import Link from "next/link";

import type { TabId } from "@/lib/routes";

import { TABS } from "./tabs";

const TAB_CLASS =
  "flex flex-1 flex-col items-center gap-1 py-2 text-[10.5px] leading-none";

/**
 * 下のタブバーの見た目。5 つのタブを、今日、記録、チャット、ビュー、設定の順に出す。
 *
 * 現在のタブは `aria-current="page"` を付け、Primary の太字にする。未実装のタブは、
 * リンクにせず、`aria-disabled="true"` の要素にする(Tab キーで止まらない)。
 *
 * @param props.current - 選ばれているタブ。どれにも入らない画面は `null`。
 */
export function TabBarView({ current }: { current: TabId | null }): ReactNode {
  return (
    <nav
      aria-label="メイン"
      className="fixed inset-x-0 bottom-0 z-30 bg-field pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      <ul className="mx-auto flex h-14 w-full max-w-2xl">
        {TABS.map(({ id, label, Icon, href }) => {
          const icon = <Icon size={22} strokeWidth={1.5} aria-hidden="true" />;
          if (href === null) {
            return (
              <li key={id} className="flex flex-1">
                <span
                  aria-disabled="true"
                  className={`${TAB_CLASS} text-dusk opacity-50`}
                >
                  {icon}
                  {label}
                </span>
              </li>
            );
          }
          const isCurrent = id === current;
          return (
            <li key={id} className="flex flex-1">
              <Link
                href={href}
                aria-current={isCurrent ? "page" : undefined}
                className={`${TAB_CLASS} no-underline outline-none focus-visible:ring-2 focus-visible:ring-primary ${
                  isCurrent ? "font-bold text-primary" : "text-dusk"
                }`}
              >
                {icon}
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

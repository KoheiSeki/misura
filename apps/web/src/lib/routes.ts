/**
 * 画面の URL。URL をコードに直接書かず、この定数を読む。
 *
 * 5 つのタブは、それぞれこの定数の 1 つに対応する。URL の構成を変えるときに、
 * 書き換える場所をここ 1 か所にするため。
 *
 */
export const ROUTES = {
  today: "/today",
  captures: "/captures",
  views: "/views",
  digest: "/views/digest",
  settings: "/settings",
  usage: "/settings/usage",
  account: "/settings/account",
  about: "/settings/about",
  login: "/login",
} as const;

/** 下のタブの識別子。左から、今日、記録、チャット、ビュー、設定の順。 */
export type TabId = "today" | "captures" | "chat" | "views" | "settings";

// タブごとの、URL の最初の部分。この下の画面は、そのタブに入る
const TAB_BASES = {
  today: "/today",
  captures: "/captures",
  views: "/views",
  settings: "/settings",
} as const;

function isUnder(pathname: string, base: string): boolean {
  return pathname === base || pathname.startsWith(`${base}/`);
}

/**
 * パスから、選ばれているタブを決める。
 *
 * 記録の詳細(`/captures/<id>`)は、記録のタブに入る。どのタブにも入らない画面
 * (ログインなど)は null。
 *
 * @param pathname - 現在のパス。
 * @returns 選ばれているタブ。どれにも入らなければ `null`。
 */
export function tabForPath(pathname: string): Exclude<TabId, "chat"> | null {
  for (const [tab, base] of Object.entries(TAB_BASES)) {
    if (isUnder(pathname, base)) {
      return tab as Exclude<TabId, "chat">;
    }
  }
  return null;
}

"use client";

import { useCallback, useSyncExternalStore, type ReactNode } from "react";
import { usePathname } from "next/navigation";

import { tabForPath } from "@/lib/routes";

import { AppHeader } from "./app-header";
import { OfflineBanner } from "./offline-banner";
import { SidebarView } from "./sidebar";
import { TabBar } from "./tab-bar";

const STORAGE_KEY = "misura.sidebar.collapsed";
const CHANGE_EVENT = "misura:sidebar-change";

function subscribe(onChange: () => void): () => void {
  window.addEventListener("storage", onChange);
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(CHANGE_EVENT, onChange);
  };
}

function readCollapsed(): boolean {
  return window.localStorage.getItem(STORAGE_KEY) === "1";
}

/**
 * ログイン後の画面の枠。狭い画面は、上にヘッダー、下にタブバー。広い画面(1024px 以上)は、
 * 左にサイドバーを出し、ヘッダーとタブバーは隠す。
 *
 * サイドバーの開閉は、ブラウザの `localStorage` に覚えさせる(別のタブにも伝える)。
 * サーバーでは開いた状態で描き、閉じた状態を覚えている人には、描いた直後に閉じる。
 *
 * @param props.children - 本文。
 */
export function AppShell({ children }: { children: ReactNode }): ReactNode {
  const pathname = usePathname();
  const collapsed = useSyncExternalStore(subscribe, readCollapsed, () => false);

  const toggle = useCallback(() => {
    window.localStorage.setItem(STORAGE_KEY, readCollapsed() ? "0" : "1");
    window.dispatchEvent(new Event(CHANGE_EVENT));
  }, []);

  return (
    <div
      data-sidebar={collapsed ? "collapsed" : "open"}
      className={collapsed ? "lg:pl-16" : "lg:pl-60"}
    >
      <SidebarView
        current={tabForPath(pathname)}
        collapsed={collapsed}
        onToggle={toggle}
      />
      <AppHeader />
      <OfflineBanner />
      <div className="pb-24 lg:pb-8">{children}</div>
      <TabBar />
    </div>
  );
}

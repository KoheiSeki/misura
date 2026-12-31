"use client";

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";

import { tabForPath } from "@/lib/routes";

import { TabBarView } from "./tab-bar-view";

/**
 * 下のタブバー。今のパスから、選ばれているタブを決めて、`TabBarView` に渡す。
 */
export function TabBar(): ReactNode {
  return <TabBarView current={tabForPath(usePathname())} />;
}

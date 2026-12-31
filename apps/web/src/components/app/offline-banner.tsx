"use client";

import { useSyncExternalStore, type ReactNode } from "react";

import { OfflineBannerView } from "./offline-banner-view";

function subscribe(onChange: () => void): () => void {
  window.addEventListener("online", onChange);
  window.addEventListener("offline", onChange);
  return () => {
    window.removeEventListener("online", onChange);
    window.removeEventListener("offline", onChange);
  };
}

/**
 * ブラウザの `online` と `offline` のイベントを聞いて、オフラインの帯を出し入れする。
 *
 * サーバーでは、つながっている前提で描く(帯を出さない)。
 */
export function OfflineBanner(): ReactNode {
  const online = useSyncExternalStore(
    subscribe,
    () => window.navigator.onLine,
    () => true,
  );
  return <OfflineBannerView online={online} />;
}

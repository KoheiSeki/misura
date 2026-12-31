// @vitest-environment jsdom

import { act, cleanup, render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";

import { OfflineBanner } from "@/components/app/offline-banner";
import { OfflineBannerView } from "@/components/app/offline-banner-view";

describe("OfflineBannerView", () => {
  it("shows a one-line banner while offline", () => {
    const html = renderToStaticMarkup(<OfflineBannerView online={false} />);

    expect(html).toContain("オフライン");
    expect(html).toContain('role="status"');
    expect(html).toContain("bg-soft");
  });

  it("shows nothing while online", () => {
    expect(renderToStaticMarkup(<OfflineBannerView online />)).toBe("");
  });
});

describe("OfflineBanner", () => {
  afterEach(() => {
    cleanup();
  });

  it("follows the browser's online and offline events", () => {
    const setOnline = (value: boolean) => {
      Object.defineProperty(window.navigator, "onLine", {
        configurable: true,
        get: () => value,
      });
      window.dispatchEvent(new Event(value ? "online" : "offline"));
    };
    render(<OfflineBanner />);
    expect(screen.queryByText("オフライン")).toBeNull();

    act(() => setOnline(false));
    expect(screen.getByText("オフライン")).toBeTruthy();

    act(() => setOnline(true));
    expect(screen.queryByText("オフライン")).toBeNull();
  });
});

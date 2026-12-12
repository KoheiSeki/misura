// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConfirmDialog } from "@/components/app/confirm-dialog";

function dialog(overrides: Partial<Parameters<typeof ConfirmDialog>[0]> = {}) {
  return (
    <ConfirmDialog
      open
      title="この記録を削除"
      description="戻せない"
      confirmLabel="削除"
      onConfirm={() => {}}
      onClose={() => {}}
      {...overrides}
    />
  );
}

describe("ConfirmDialog", () => {
  afterEach(() => {
    cleanup();
  });

  it("shows the title, the description and the two buttons while open", () => {
    render(dialog());

    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByText("この記録を削除")).toBeTruthy();
    expect(screen.getByText("戻せない")).toBeTruthy();
    expect(screen.getByRole("button", { name: "閉じる" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "削除" })).toBeTruthy();
  });

  it("shows nothing while closed", () => {
    render(dialog({ open: false }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText("この記録を削除")).toBeNull();
  });

  it("calls onClose from the close button and onConfirm from the confirm button", () => {
    const onClose = vi.fn();
    const onConfirm = vi.fn();
    render(dialog({ onClose, onConfirm }));

    fireEvent.click(screen.getByRole("button", { name: "閉じる" }));
    expect(onClose).toHaveBeenCalledOnce();
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "削除" }));
    expect(onConfirm).toHaveBeenCalledOnce();
  });

  it("draws a dimmed backdrop and a framed panel without a shadow", () => {
    render(dialog());

    const panel = screen.getByRole("dialog");
    expect(panel.className).toContain("border-line");
    expect(panel.className).not.toMatch(/shadow-(\[|xs|sm|md|lg|xl)/);
    expect(document.body.innerHTML).toContain("bg-ink/45");
    expect(document.body.innerHTML).not.toMatch(/#[0-9a-fA-F]{6}/);
  });
});

// @vitest-environment jsdom

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { createCaptureActionMock } = vi.hoisted(() => ({
  createCaptureActionMock: vi.fn(),
}));

vi.mock("@/features/capture/actions", () => ({
  createCaptureAction: createCaptureActionMock,
}));

import { CaptureComposer } from "@/features/capture/capture-composer";

const saved = () => ({
  status: "success",
  data: { id: "capture-1" },
  message: "記録しました。",
});

async function submit(text: string) {
  fireEvent.input(screen.getByPlaceholderText("何を残しますか"), {
    target: { value: text },
  });
  fireEvent.click(screen.getByRole("button", { name: "記録する" }));
  await act(async () => {
    await Promise.resolve();
  });
}

describe("CaptureComposer message", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("shows the success message for a few seconds and then removes it", async () => {
    createCaptureActionMock.mockImplementation(async () => saved());
    render(<CaptureComposer />);

    await submit("牛乳");
    expect(screen.getByText("記録しました。")).toBeTruthy();

    await act(() => vi.advanceTimersByTimeAsync(3900));
    expect(screen.getByText("記録しました。")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(screen.queryByText("記録しました。")).toBeNull();
  });

  it("shows the message again, for its full time, after another capture", async () => {
    createCaptureActionMock.mockImplementation(async () => saved());
    render(<CaptureComposer />);
    await submit("牛乳");
    await act(() => vi.advanceTimersByTimeAsync(3000));

    await submit("卵");
    await act(() => vi.advanceTimersByTimeAsync(3000));

    expect(screen.getByText("記録しました。")).toBeTruthy();
  });

  it("keeps a failure message until the next send", async () => {
    createCaptureActionMock.mockResolvedValue({
      status: "error",
      message: "問題が発生しました。もう一度お試しください",
    });
    render(<CaptureComposer />);

    await submit("牛乳");
    await act(() => vi.advanceTimersByTimeAsync(60_000));

    expect(
      screen.getByText("問題が発生しました。もう一度お試しください"),
    ).toBeTruthy();
  });

  it("keeps the text after a failure and empties the field after a success", async () => {
    createCaptureActionMock.mockResolvedValueOnce({
      status: "error",
      message: "問題が発生しました。もう一度お試しください",
    });
    createCaptureActionMock.mockImplementation(async () => saved());
    render(<CaptureComposer />);
    const field = screen.getByPlaceholderText(
      "何を残しますか",
    ) as HTMLTextAreaElement;

    await submit("牛乳");
    expect(field.value).toBe("牛乳");

    fireEvent.click(screen.getByRole("button", { name: "記録する" }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(field.value).toBe("");
    expect(screen.queryByRole("button", { name: "記録する" })).toBeNull();
  });
});

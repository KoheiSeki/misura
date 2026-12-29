// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { CaptureComposerView } from "@/features/capture/capture-composer-view";

describe("CaptureComposerView input", () => {
  afterEach(() => {
    cleanup();
  });

  it("shows the send icon once text is typed and hides it when cleared", () => {
    render(<CaptureComposerView />);
    const field = screen.getByPlaceholderText("何を残しますか");

    expect(screen.queryByLabelText("記録する")).toBeNull();

    fireEvent.input(field, { target: { value: "牛乳を買う" } });
    expect(screen.getByLabelText("記録する")).toBeTruthy();

    fireEvent.input(field, { target: { value: "   " } });
    expect(screen.queryByLabelText("記録する")).toBeNull();
  });

  it("hides the send icon again when the form is reset after a send", () => {
    const { container } = render(<CaptureComposerView defaultValue="牛乳" />);
    expect(screen.getByLabelText("記録する")).toBeTruthy();

    fireEvent.reset(container.querySelector("form") as HTMLFormElement);

    expect(screen.queryByLabelText("記録する")).toBeNull();
  });

  it("shows the result message outside the input panel", () => {
    const { container } = render(
      <CaptureComposerView message="記録しました。" />,
    );
    const form = container.querySelector("form") as HTMLFormElement;
    const message = screen.getByText("記録しました。");

    expect(form.contains(message)).toBe(false);
  });
});

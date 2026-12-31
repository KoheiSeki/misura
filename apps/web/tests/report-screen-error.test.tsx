// @vitest-environment jsdom

import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const captureException = vi.hoisted(() => vi.fn());
vi.mock("@sentry/nextjs", () => ({ captureException }));

import ErrorPage from "@/app/error";
import GlobalError from "@/app/global-error";

afterEach(() => {
  cleanup();
  captureException.mockClear();
});

describe.each([
  ["error.tsx", ErrorPage],
  ["global-error.tsx", GlobalError],
])("%s", (_name, Page) => {
  it("reports an error of the screen once", () => {
    const error = new Error("x");
    const { rerender } = render(<Page error={error} reset={vi.fn()} />, {
      container: document,
    });
    rerender(<Page error={error} reset={vi.fn()} />);

    expect(captureException).toHaveBeenCalledExactlyOnceWith(error);
  });

  it("leaves an error of the server to the server, which has the original", () => {
    const error = Object.assign(new Error("x"), { digest: "123" });
    render(<Page error={error} reset={vi.fn()} />, { container: document });

    expect(captureException).not.toHaveBeenCalled();
  });
});

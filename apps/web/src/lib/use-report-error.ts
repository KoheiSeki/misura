import * as Sentry from "@sentry/nextjs";
import { useEffect } from "react";

/**
 * エラーの画面に届いた例外を、Sentry に送る。エラーの画面が受け止めた例外は、自動では送られない。
 *
 * `digest` があるのは、server で起きたエラー。server が元の例外を送っている
 * (`instrumentation.ts` の `onRequestError`)ので、ここでは送らない。
 *
 * @param error - エラーの画面が Next.js から受け取った例外。
 */
export function useReportError(error: Error & { digest?: string }) {
  useEffect(() => {
    if (error.digest === undefined) {
      Sentry.captureException(error);
    }
  }, [error]);
}

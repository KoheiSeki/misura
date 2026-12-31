import * as Sentry from "@sentry/nextjs";

import { getErrorReportingOptions } from "@/lib/error-reporting";

/**
 * server の起動時に、Next.js が 1 回呼ぶ。Sentry を初期化する。
 *
 * trace を使わないので、OpenTelemetry の設定は止める。
 */
export function register() {
  const options = getErrorReportingOptions();
  if (options) {
    Sentry.init({ ...options, enableOpenTelemetrySetup: false });
  }
}

/**
 * server で起きた想定外のエラー(画面の描画、Server Action、proxy)を送る。redirect と notFound は、
 * エラーではないので、SDK が除く。
 */
export const onRequestError = Sentry.captureRequestError;

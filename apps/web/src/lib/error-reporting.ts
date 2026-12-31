import type { ErrorEvent, ExhaustiveDataCollection } from "@sentry/nextjs";

/**
 * 使う integration の名前。画面と server の両方の分を並べる。
 *
 * SDK の既定に任せると、trace、session、直前の操作や通信の記録も入る。SDK を上げたときに
 * 増えたものも入らないように、除くものではなく、残すものを書く。
 */
const KEPT_INTEGRATIONS = new Set([
  "EventFilters",
  "FunctionToString",
  "LinkedErrors",
  "Dedupe",
  // 画面
  "BrowserApiErrors",
  "GlobalHandlers",
  "NextjsClientStackFrameNormalization",
  // server
  "OnUncaughtException",
  "OnUnhandledRejection",
  "ContextLines",
]);

const DATA_COLLECTION = {
  userInfo: false,
  cookies: false,
  httpHeaders: { request: false, response: false },
  httpBodies: [],
  urlQueryParams: false,
  graphQL: { document: false, variables: false },
  genAI: { inputs: false, outputs: false },
  mcp: { inputs: false, outputs: false },
  databaseQueryData: false,
  queues: false,
  hostName: false,
  stackFrameVariables: false,
  frameContextLines: 5,
} satisfies ExhaustiveDataCollection;

/**
 * Sentry の初期化に渡す設定を作る。画面と server で、同じものを使う。
 *
 * 送るのは、想定外のエラーだけ。trace と画面の録画は入れない。api の失敗は、api が自分で送る。
 *
 * 環境変数は、画面にも埋め込むので、名前を `NEXT_PUBLIC_` で始め、`process.env.名前` と
 * 直接書く。DSN は、送ることしかできない公開の値なので、画面に出てもよい。
 *
 * @returns `Sentry.init` に渡す設定。DSN が空なら null で、初期化しない。
 */
export function getErrorReportingOptions() {
  const dsn = process.env.NEXT_PUBLIC_SENTRY_DSN;
  if (!dsn) {
    return null;
  }
  return {
    dsn,
    environment: process.env.NEXT_PUBLIC_MISURA_ENVIRONMENT || "local",
    release: process.env.NEXT_PUBLIC_MISURA_RELEASE || "unknown",
    integrations: keepListedIntegrations,
    dataCollection: DATA_COLLECTION,
    maxBreadcrumbs: 0,
    // 空にしないと、api や Supabase への通信に、Sentry の trace のヘッダーが付く
    tracePropagationTargets: [],
    beforeSend: removeUserText,
  };
}

function keepListedIntegrations<T extends { name: string }>(defaults: T[]) {
  return defaults.filter(({ name }) => KEPT_INTEGRATIONS.has(name));
}

/**
 * 送る直前のエラーから、記録の本文が入り得るものを消す。種類と場所だけを残す。
 *
 * 検索語は URL に入るので、URL を持つ項目(request、`request_path`、frame の場所)も対象にする。
 */
function removeUserText(event: ErrorEvent): ErrorEvent {
  delete event.message;
  delete event.logentry;
  delete event.request;
  delete event.user;
  delete event.extra;
  delete event.contexts?.nextjs?.request_path;

  for (const exception of event.exception?.values ?? []) {
    exception.value = "";
    for (const frame of exception.stacktrace?.frames ?? []) {
      frame.filename = frame.filename?.split(/[?#]/)[0];
      frame.abs_path = frame.abs_path?.split(/[?#]/)[0];
    }
  }
  return event;
}

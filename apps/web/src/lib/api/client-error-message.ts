import type { ApiClientError, ApiProblem } from "./request-api";

/** エラーの文の下に出す、次の行動の種類。 */
export type ApiErrorAction = "reload" | "login" | "home";

export type ApiClientErrorPresentation = {
  message: string;
  action?: ApiErrorAction;
  /** サーバー側の障害(500 など)のときだけ付く。問い合わせのための参照 ID。 */
  requestId?: string;
  /** 入力欄のすぐ下に、文だけ出すための、フィールドごとのエラー。 */
  fieldErrors?: { pointer: string; detail: string }[];
};

const MESSAGES = {
  network: "通信に失敗しました。接続を確認して、もう一度お試しください",
  timeout: "応答がありませんでした。しばらくして、もう一度お試しください",
  sessionExpired: "ログインの有効期限が切れました",
  loginRequired: "ログインが必要です",
  forbidden: "この操作は、できません",
  notFound: "ページが見つかりません",
  invalidInput: "入力内容を確認して、もう一度お試しください",
  rejected: "操作を完了できませんでした。もう一度お試しください",
  rateLimited:
    "操作が続いたため、受け付けを止めています。少し待ってから、もう一度お試しください",
  conflict:
    "状態が変わったため、操作できませんでした。画面を読み込み直してください",
  server: "問題が発生しました。もう一度お試しください",
} as const;

/** 401 Problem のみ再ログイン導線を出す（500 等と区別）。 */
export function shouldOfferReLogin(error: ApiClientError): boolean {
  return error.kind === "problem" && error.problem.status === 401;
}

/**
 * API の失敗を、画面に出す 1 文と、次の行動にする。
 *
 * API が返す英語の `title` や `detail` は、画面に出さない。技術的な言葉(認証、不正な応答、
 * JSON ポインタなど)を、利用者に見せないため。参照 ID は、サーバー側の障害(500 など)の
 * ときだけ付ける(問い合わせのため)。401 の API の Problem と、クライアント側の未認証は、
 * 別の文にして、区別を保つ(認証の失敗と、インフラの障害を取り違えない約束)。
 *
 * @param error - 取得か操作の失敗。
 * @returns 画面に出す内容。中断(`aborted`)は、利用者が止めたので、`null`(出さない)。
 */
export function presentApiClientError(
  error: ApiClientError,
): ApiClientErrorPresentation | null {
  switch (error.kind) {
    case "aborted":
      return null;
    case "unauthenticated":
      return { message: MESSAGES.loginRequired, action: "login" };
    case "network":
      return { message: MESSAGES.network, action: "reload" };
    case "timeout":
      return { message: MESSAGES.timeout, action: "reload" };
    case "invalid-response":
      return { message: MESSAGES.server, action: "reload" };
    case "problem":
      return presentProblem(error.problem);
  }
}

function presentProblem(problem: ApiProblem): ApiClientErrorPresentation {
  const { status } = problem;
  if (status === 401) {
    return { message: MESSAGES.sessionExpired, action: "login" };
  }
  if (status === 403) {
    return { message: MESSAGES.forbidden };
  }
  if (status === 404) {
    return { message: MESSAGES.notFound, action: "home" };
  }
  if (status === 409) {
    return { message: MESSAGES.conflict, action: "reload" };
  }
  if (status === 429) {
    return { message: MESSAGES.rateLimited };
  }
  if (status >= 500) {
    return {
      message: MESSAGES.server,
      action: "reload",
      requestId: problem.requestId,
    };
  }

  const fieldErrors = problem.errors?.map(({ pointer, detail }) => ({
    pointer,
    detail,
  }));
  return {
    message:
      status === 400 || status === 422
        ? MESSAGES.invalidInput
        : MESSAGES.rejected,
    ...(fieldErrors && fieldErrors.length > 0 ? { fieldErrors } : {}),
  };
}

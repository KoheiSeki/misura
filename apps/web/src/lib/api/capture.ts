import "server-only";

import {
  type ApiResponseWithMetaListCaptureResponseCursorMeta,
  type CaptureMessageResponse,
  type CaptureResponse,
  acceptCaptureScenario,
  createCapture,
  createCaptureReply,
  deleteCapture,
  getCapture,
  listCaptureMessages,
  listCaptures,
  listTodayCaptures,
  markCaptureScenarioDone,
  retryCapture,
  searchCaptures,
  unmarkCaptureScenarioDone,
  updateCapture,
} from "@misura/api-client";
import {
  ApiResult,
  normalizeGeneratedEmptyResult,
  normalizeGeneratedEnvelopeResult,
  normalizeGeneratedResult,
} from "./request-api";
import { getServerApiContext } from "./server-context";
import { CaptureSearch } from "./capture-search";

type ListCapturesParams = {
  limit?: number;
  cursor?: string;
};

type ListTodayCapturesParams = {
  limit?: number;
};

/**
 * 完了した記録を、自分の分だけ検索する。
 *
 * @param search.q - 検索語。1 文字以上 200 文字以下。
 * @returns 近い順の記録。最大 20 件で、見つからなければ空の配列。
 */
export async function searchCapturesFromApi({
  q,
}: CaptureSearch): Promise<ApiResult<CaptureResponse[]>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await searchCaptures({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    query: { q },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 記録を 1 件取得する。
 *
 * @param captureId - 取得する記録の id。
 * @returns 記録。シナリオと聞き返し文があれば含む。無ければ not-found の失敗。
 */
export async function getCaptureFromApi(
  captureId: string,
): Promise<ApiResult<CaptureResponse>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await getCapture({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 今日やることを、優先度の高い順に取得する。
 *
 * @param params.limit - 取得する最大件数。省略すると API の既定値になる。
 * @returns 優先度の高い順の記録。シナリオを含む。
 */
export async function listTodayCapturesFromApi({
  limit,
}: ListTodayCapturesParams = {}): Promise<ApiResult<CaptureResponse[]>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await listTodayCaptures({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    query: {
      limit,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 自分の記録を、新しい順に 1 ページ取得する。
 *
 * @param params.limit - 1 ページの件数。既定は 20。
 * @param params.cursor - 前のページの `meta.nextCursor`。省略すると先頭のページ。
 * @returns 記録と、続きを読むための `meta`(`nextCursor`、`hasNextPage`)。
 */
export async function listCapturesFromApi({
  limit = 20,
  cursor,
}: ListCapturesParams = {}): Promise<
  ApiResult<ApiResponseWithMetaListCaptureResponseCursorMeta>
> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await listCaptures({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    query: {
      limit,
      cursor,
    },
  });
  return normalizeGeneratedEnvelopeResult(result);
}

/**
 * 記録に付いた、聞き返しと返信のやり取りを、古い順に読む。
 *
 * 記録の詳細に、thread を出すために使う。`clarificationText` は最新の聞き返しだけなので、
 * 2 回目以降の返信のあとは、これまでのやり取りを、ここから読む。
 *
 * @param captureId - やり取りを読む記録の id。
 * @returns position の昇順のメッセージ。聞き返しの無い記録なら空の配列。自分の記録でない、
 *   または無ければ not-found の失敗。
 */
export async function listCaptureMessagesFromApi(
  captureId: string,
): Promise<ApiResult<CaptureMessageResponse[]>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await listCaptureMessages({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 記録を作り、AI による処理を予約する。
 *
 * 同じ冪等キーと本文の再送は、新しく作らず、既存の記録を返す。
 *
 * @param rawText - 記録の本文。
 * @param idempotencyKey - 作成の冪等キー。再送のときは同じ値を使う。
 * @returns 作成した記録。status は pending。
 */
export async function createCaptureFromApi(
  rawText: string,
  idempotencyKey: string,
): Promise<ApiResult<CaptureResponse>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await createCapture({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    body: {
      rawText,
    },
    headers: {
      "Idempotency-Key": idempotencyKey,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 記録の本文を更新する。更新できるのは pending と failed の記録だけ。
 *
 * @param captureId - 更新する記録の id。
 * @param rawText - 新しい本文。
 * @returns 更新後の記録。
 */
export async function updateCaptureFromApi(
  captureId: string,
  rawText: string,
): Promise<ApiResult<CaptureResponse>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await updateCapture({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    body: {
      rawText,
    },
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * failed の記録を、もう一度処理に回す。
 *
 * @param captureId - やり直す記録の id。
 * @returns 処理の世代が進み、status が pending に戻った記録。
 */
export async function retryCaptureFromApi(
  captureId: string,
): Promise<ApiResult<CaptureResponse>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await retryCapture({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 提案されたシナリオを、確認して accepted にする。
 *
 * @param captureId - シナリオを確認する記録の id。
 * @returns 更新後の記録。
 */
export async function acceptCaptureScenarioFromApi(
  captureId: string,
): Promise<ApiResult<CaptureResponse>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await acceptCaptureScenario({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 記録のシナリオを、完了にする。
 *
 * 繰り返し呼んでも結果は同じで、最初の完了時刻が残る。
 *
 * @param captureId - 完了にする記録の id。
 * @returns 更新後の記録。シナリオの `doneAt` が入る。
 */
export async function markCaptureScenarioDoneFromApi(
  captureId: string,
): Promise<ApiResult<CaptureResponse>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await markCaptureScenarioDone({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 記録を削除する。シナリオと embedding も一緒に消える。
 *
 * @param captureId - 削除する記録の id。
 * @returns 成功したときは値を持たない。
 */
export async function deleteCaptureFromApi(
  captureId: string,
): Promise<ApiResult<void>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await deleteCapture({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedEmptyResult(result);
}

/**
 * 記録のシナリオを、未完了に戻す。
 *
 * 完了にしていない記録に呼んでも、エラーにならない。
 *
 * @param captureId - 未完了に戻す記録の id。
 * @returns 更新後の記録。シナリオの `doneAt` は `null` になる。
 */
export async function unmarkCaptureScenarioDoneFromApi(
  captureId: string,
): Promise<ApiResult<CaptureResponse>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await unmarkCaptureScenarioDone({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedResult(result);
}

/**
 * 聞き返しへの返信を送り、記録を、もう一度処理に回す。
 *
 * 本文の検証(空白だけ、500 文字を超える)は、api が行い、422 の失敗になる。答えを待つ
 * 聞き返しが無い記録(処理中、返信済みで再処理を待つ記録など)は、409 の失敗になる。
 * どちらも、そのまま失敗として返す。文言を決めるのは、呼び出し側(Server Action)。
 *
 * @param captureId - 返信する記録の id。
 * @param body - 返信の本文。前後の空白は、api が除く。
 * @returns 処理の世代が進み、status が pending に戻った記録。`clarificationText` は `null`。
 */
export async function replyToCaptureFromApi(
  captureId: string,
  body: string,
): Promise<ApiResult<CaptureResponse>> {
  const context = await getServerApiContext();
  if (!context.ok) {
    return context;
  }

  const result = await createCaptureReply({
    baseUrl: context.baseUrl,
    auth: context.accessToken,
    body: {
      body,
    },
    path: {
      capture_id: captureId,
    },
  });
  return normalizeGeneratedResult(result);
}

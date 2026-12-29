"use server";

import {
  acceptCaptureScenarioFromApi,
  createCaptureFromApi,
  deleteCaptureFromApi,
  getCaptureFromApi,
  listCaptureMessagesFromApi,
  listCapturesFromApi,
  markCaptureScenarioDoneFromApi,
  replyToCaptureFromApi,
  retryCaptureFromApi,
  unmarkCaptureScenarioDoneFromApi,
  updateCaptureFromApi,
} from "@/lib/api/capture";
import { ROUTES } from "@/lib/routes";
import type {
  AcceptCaptureScenarioActionState,
  CaptureFieldErrors,
  CreateCaptureActionState,
  DeleteCaptureActionState,
  GetCaptureActionState,
  ListCaptureMessagesActionState,
  ListCapturesActionState,
  MarkScenarioDoneActionState,
  ReplyToCaptureActionState,
  RetryCaptureActionState,
  UnmarkScenarioDoneActionState,
  UpdateCaptureActionState,
} from "./capture-action-state";
import { revalidatePath } from "next/cache";
import { notFound, redirect } from "next/navigation";
import { toActionErrorState } from "@/lib/api/action-error";
import { ApiClientErrorPresentation } from "@/lib/api/client-error-message";

/**
 * 入力欄の本文で記録を作り、記録の一覧を更新する。
 *
 * `useActionState` から呼ぶので、前の状態とフォームを受け取る。冪等キーはフォームに
 * 入れて送る。同じ入力を送り直しても、記録が 2 つにならないようにするため。本文の
 * 誤り(422)は、入力欄の下に出すエラーにする。
 *
 * @param _prev - 前の状態。使わない(`useActionState` の決まった形)。
 * @param formData - `rawText`(本文)と `idempotencyKey`(冪等キー)を持つフォーム。
 * @returns 成功したときは作った記録。失敗したときは、画面と入力欄に出すメッセージ。
 */
export async function createCaptureAction(
  _prev: CreateCaptureActionState,
  formData: FormData,
): Promise<CreateCaptureActionState> {
  const rawText = formData.get("rawText");
  const idempotencyKey = formData.get("idempotencyKey");

  if (typeof rawText !== "string") {
    return {
      status: "error",
      fieldErrors: {
        rawText: "入力内容を確認してください。",
      },
      message: "記録できませんでした。",
    };
  }

  if (typeof idempotencyKey !== "string") {
    return {
      status: "error",
      message: "リクエストを処理できませんでした。",
    };
  }

  const result = await createCaptureFromApi(rawText, idempotencyKey);
  if (!result.ok) {
    return toActionErrorState(result.error, mapCaptureFieldErrors);
  }
  revalidatePath("/captures");

  return {
    status: "success",
    data: result.data,
    message: "記録しました。",
  };
}

/**
 * 記録の一覧の続きを、カーソルの位置から読む。
 *
 * 最初のページはサーバー側で読み、2 ページ目からは、この操作で画面から読み足す。
 *
 * @param cursor - 前のページが返した、次のページのカーソル。空だと API を呼ばずにエラーを返す。
 * @returns 成功したときは、記録の配列と次のカーソル。失敗したときは、画面に出すメッセージ。
 */
export async function listCapturesAction(
  cursor: string,
): Promise<ListCapturesActionState> {
  if (typeof cursor !== "string" || cursor.length === 0) {
    return {
      status: "error",
      message: "カーソルが不正です。",
    };
  }

  const result = await listCapturesFromApi({ cursor });
  if (!result.ok) {
    return toActionErrorState(result.error);
  }

  return {
    status: "success",
    data: result.data,
  };
}

/**
 * 記録のやり取り(聞き返しと返信)を、古い順に読む。
 *
 * 404 でも notFound にせず、エラーの状態で返す。やり取りが読めなくても、記録の本文と
 * 分類は見られるので、詳細画面の全体をエラーにしないため。
 *
 * @param captureId - 読む記録の id。空だと API を呼ばずにエラーを返す。
 * @returns 成功したときは、position の昇順のメッセージ。聞き返しの無い記録は空の配列。
 *   失敗したときは、画面に出すメッセージ。
 */
export async function listCaptureMessagesAction(
  captureId: string,
): Promise<ListCaptureMessagesActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "やり取りを読み込めませんでした。",
    };
  }

  const result = await listCaptureMessagesFromApi(captureId);
  if (!result.ok) {
    return toActionErrorState(result.error);
  }

  return {
    status: "success",
    data: result.data,
  };
}

/**
 * 記録を 1 件読み直す。
 *
 * 記録が処理中(pending と processing)の間、詳細画面が状態の変化を知るために、
 * 繰り返し呼ぶ。404 でも notFound にせず、エラーの状態で返す。読み直しの失敗で、
 * 表示中の画面を壊さないため。
 *
 * @param captureId - 読む記録の id。空だと API を呼ばずにエラーを返す。
 * @returns 成功したときは今の記録。失敗したときは、画面に出すメッセージ。
 */
export async function getCaptureAction(
  captureId: string,
): Promise<GetCaptureActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "記録を取得できませんでした。",
    };
  }

  const result = await getCaptureFromApi(captureId);
  if (!result.ok) {
    return toActionErrorState(result.error);
  }

  return {
    status: "success",
    data: result.data,
  };
}

/**
 * 処理に失敗した記録を、もう一度処理に回し、一覧と詳細を更新する。
 *
 * やり直せるのは failed の記録だけで、ほかは 409 の共通の文になる。
 *
 * @param captureId - やり直す記録の id。空だと API を呼ばずにエラーを返す。
 * @returns 成功したときは、処理に戻った記録(pending)と、画面に出す文。
 *   失敗したときは、画面に出すメッセージ。
 */
export async function retryCaptureAction(
  captureId: string,
): Promise<RetryCaptureActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "やり直しを開始できませんでした。",
    };
  }

  const result = await retryCaptureFromApi(captureId);
  if (!result.ok) {
    return toActionErrorState(result.error);
  }

  revalidatePath("/captures");
  revalidatePath(`/captures/${captureId}`);
  return {
    status: "success",
    data: result.data,
    message: "もう一度整えています。",
  };
}

/**
 * 記録に提案されたシナリオを受け入れ、一覧と詳細を更新する。
 *
 * 受け入れられるのは proposed のシナリオだけで、ほかは 409 の共通の文になる。
 *
 * @param captureId - シナリオを受け入れる記録の id。空だと API を呼ばずにエラーを返す。
 * @returns 成功したときは更新後の記録。失敗したときは、画面に出すメッセージ。
 */
export async function acceptCaptureScenarioAction(
  captureId: string,
): Promise<AcceptCaptureScenarioActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "追加できませんでした。",
    };
  }

  const result = await acceptCaptureScenarioFromApi(captureId);
  if (!result.ok) {
    return toActionErrorState(result.error);
  }

  revalidatePath("/captures");
  revalidatePath(`/captures/${captureId}`);
  return {
    status: "success",
    data: result.data,
  };
}

/**
 * 記録の本文を書き換え、一覧と詳細を更新する。
 *
 * `useActionState` の関数から、id を足して呼ぶので、id のあとに前の状態とフォームを受け取る。
 * 404 は、記録が無くなっているので、詳細画面ごと not found にする。本文の誤り(422)は、
 * 入力欄の下に出すエラーにする。
 *
 * @param captureId - 書き換える記録の id。空だと API を呼ばずにエラーを返す。
 * @param _prev - 前の状態。使わない(`useActionState` の決まった形)。
 * @param formData - `rawText`(新しい本文)を持つフォーム。
 * @returns 成功したときは更新後の記録と、画面に出す文。失敗したときは、画面と入力欄に
 *   出すメッセージ。
 */
export async function updateCaptureAction(
  captureId: string,
  _prev: UpdateCaptureActionState,
  formData: FormData,
): Promise<UpdateCaptureActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "更新対象が不正です。",
    };
  }
  const rawText = formData.get("rawText");

  if (typeof rawText !== "string") {
    return {
      status: "error",
      fieldErrors: {
        rawText: "入力内容を確認してください。",
      },
      message: "更新に失敗しました。",
    };
  }

  const result = await updateCaptureFromApi(captureId, rawText);
  if (!result.ok) {
    if (
      result.error.kind === "problem" &&
      result.error.problem.status === 404
    ) {
      notFound();
    }

    return toActionErrorState(result.error, mapCaptureFieldErrors);
  }
  revalidatePath("/captures");
  revalidatePath(`/captures/${captureId}`);

  return {
    status: "success",
    data: result.data,
    message: "更新しました。",
  };
}

/**
 * 記録のシナリオを完了にし、今日やることの一覧と詳細を更新する。
 *
 * 一覧の 1 行が消えても画面全体は 404 にせず、失敗は行の近くに出すエラーとして返す。
 * 未認証のときはログインへ移る。
 *
 * @param captureId - 完了にする記録の id。空だとAPIを呼ばずにエラーを返す。
 * @returns 成功したときは更新後の記録。失敗したときは画面に出すメッセージ。
 */
export async function markScenarioDoneAction(
  captureId: string,
): Promise<MarkScenarioDoneActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "完了にできませんでした。",
    };
  }

  const result = await markCaptureScenarioDoneFromApi(captureId);
  if (!result.ok) {
    return toActionErrorState(result.error);
  }
  revalidatePath(ROUTES.today);
  revalidatePath(`/captures/${captureId}`);
  return {
    status: "success",
    data: result.data,
  };
}

/**
 * 記録を消し、記録の一覧へ移る。
 *
 * 成功したときは、一覧へ redirect するので、値を返さない。404 は、記録がもう無いので、
 * 詳細画面ごと not found にする。
 *
 * @param captureId - 消す記録の id。空だと API を呼ばずにエラーを返す。
 * @returns 失敗したときだけ、画面に出すメッセージ。
 */
export async function deleteCaptureAction(
  captureId: string,
): Promise<DeleteCaptureActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "削除に失敗しました。",
    };
  }

  const result = await deleteCaptureFromApi(captureId);
  if (!result.ok) {
    if (
      result.error.kind === "problem" &&
      result.error.problem.status === 404
    ) {
      notFound();
    }

    return toActionErrorState(result.error);
  }
  revalidatePath("/captures");
  redirect("/captures");
}

/**
 * 記録のシナリオを未完了に戻し、今日やることの一覧と詳細を更新する。
 *
 * @param captureId - 未完了に戻す記録の id。空だとAPIを呼ばずにエラーを返す。
 * @returns 成功したときは更新後の記録。失敗したときは画面に出すメッセージ。
 */
export async function unmarkScenarioDoneAction(
  captureId: string,
): Promise<UnmarkScenarioDoneActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "未完了に戻せませんでした。",
    };
  }

  const result = await unmarkCaptureScenarioDoneFromApi(captureId);
  if (!result.ok) {
    return toActionErrorState(result.error);
  }
  revalidatePath(ROUTES.today);
  revalidatePath(`/captures/${captureId}`);
  return {
    status: "success",
    data: result.data,
  };
}

/**
 * 聞き返しへの返信を送り、記録をもう一度処理に回す。
 *
 * 空白だけの返信と 500 文字を超える返信は、API を呼ばずに欄の下のエラーにする。
 * 409(返信を待つ状態ではなくなった。別のタブで返信済み、処理中、聞き返しの上限、
 * のどれか)と 429 は、ほかの操作と同じ共通の文になる。成功したら、一覧と詳細の
 * 両方に pending を出すため、2 つのパスを更新する。
 *
 * @param captureId - 返信する記録の id。空だと API を呼ばずにエラーを返す。
 * @param body - 返信の本文。そのまま送り、前後の空白は API が除く。
 * @returns 成功したときは、処理に戻った記録。失敗したときは、欄の下に出すメッセージ。
 */
export async function replyToCaptureAction(
  captureId: string,
  body: string,
): Promise<ReplyToCaptureActionState> {
  if (typeof captureId !== "string" || captureId.length === 0) {
    return {
      status: "error",
      message: "返信を送れませんでした。",
    };
  }
  if (typeof body !== "string" || body.trim().length < 1) {
    return {
      status: "error",
      message: "返信を入力してください。",
    };
  }
  if ([...body.trim()].length > 500) {
    return {
      status: "error",
      message: "返信は 500 文字以内で入力してください。",
    };
  }

  const result = await replyToCaptureFromApi(captureId, body);
  if (!result.ok) {
    return toActionErrorState(result.error);
  }
  revalidatePath(ROUTES.captures);
  revalidatePath(`/captures/${captureId}`);
  return {
    status: "success",
    data: result.data,
  };
}

function mapCaptureFieldErrors(
  presentation: ApiClientErrorPresentation,
): CaptureFieldErrors | undefined {
  const rawText = presentation.fieldErrors?.find(
    ({ pointer }) => pointer === "/rawText",
  )?.detail;
  return rawText ? { rawText } : undefined;
}

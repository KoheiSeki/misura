import type {
  ApiResponseWithMetaListCaptureResponseCursorMeta,
  CaptureMessageResponse,
  CaptureResponse,
} from "@misura/api-client";
import type { ActionState } from "@/lib/action-state";

/** 記録の本文の欄に出すエラー。API の `/rawText` の誤りを、欄の下の文にする。 */
export type CaptureFieldErrors = {
  rawText?: string;
};
/** 記録を作る操作の結果。成功すると、作った記録を持つ。 */
export type CreateCaptureActionState = ActionState<
  CaptureResponse,
  CaptureFieldErrors
>;

/** 記録の一覧の続きを読む操作の結果。成功すると、記録の配列と次のカーソルを持つ。 */
export type ListCapturesActionState =
  ActionState<ApiResponseWithMetaListCaptureResponseCursorMeta>;
/**
 * 記録のやり取り(聞き返しと返信)を読む操作の結果。成功すると、position の昇順の
 * メッセージを持つ。聞き返しの無い記録は、空の配列で成功になる。
 */
export type ListCaptureMessagesActionState = ActionState<
  CaptureMessageResponse[]
>;

/** 記録を作るフォームの、送る前の状態。 */
export const initialCreateCaptureActionState: CreateCaptureActionState = {
  status: "idle",
};

/** 記録の本文を書き換える操作の結果。成功すると、更新後の記録を持つ。 */
export type UpdateCaptureActionState = ActionState<
  CaptureResponse,
  CaptureFieldErrors
>;
/** 記録を消す操作の結果。成功すると一覧へ移るので、持つ値は無い。 */
export type DeleteCaptureActionState = ActionState<void>;
/** 記録を 1 件読み直す操作の結果。成功すると、今の記録を持つ。 */
export type GetCaptureActionState = ActionState<CaptureResponse>;
/** 処理をやり直す操作の結果。成功すると、処理に戻った記録(pending)を持つ。 */
export type RetryCaptureActionState = ActionState<CaptureResponse>;
/** シナリオを受け入れる操作の結果。成功すると、更新後の記録を持つ。 */
export type AcceptCaptureScenarioActionState = ActionState<CaptureResponse>;
/** 完了にする操作の結果。成功すると、更新後の記録を持つ。 */
export type MarkScenarioDoneActionState = ActionState<CaptureResponse>;
/** 未完了に戻す操作の結果。成功すると、更新後の記録を持つ。 */
export type UnmarkScenarioDoneActionState = ActionState<CaptureResponse>;
/**
 * 聞き返しへの返信の操作の結果。成功すると、もう一度処理に回った記録(pending)を持つ。
 *
 * 入力欄ごとのエラーは持たない。返信の欄は 1 つだけで、空白だけの返信と 409 は、
 * 欄の下に出す 1 つの文(`message`)で足りるため。
 */
export type ReplyToCaptureActionState = ActionState<CaptureResponse>;

/** 記録の本文を書き換えるフォームの、送る前の状態。 */
export const initialUpdateCaptureActionState: UpdateCaptureActionState = {
  status: "idle",
};
/** 返信のフォームの、送る前の状態。 */
export const initialReplyToCaptureActionState: ReplyToCaptureActionState = {
  status: "idle",
};

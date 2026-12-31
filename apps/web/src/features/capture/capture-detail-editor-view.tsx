import type { ComponentProps, ReactNode } from "react";
import { Pencil, Sun } from "lucide-react";

import { BackLink } from "@/components/app/back-link";
import { NavRow } from "@/components/app/nav-row";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ROUTES } from "@/lib/routes";

import { InlineError } from "./inline-error";
import { SectionHeading } from "./section-heading";
import { TEXT_BUTTON } from "./text-button-class";
import { CaptureReplyForm } from "./capture-reply-form";
import { CaptureThread, type CaptureThreadMessageView } from "./capture-thread";

type ButtonProps = Omit<ComponentProps<"button">, "children">;

type CaptureDetailEditorViewProps = {
  defaultValue: string;
  timeLabel: string;
  statusMessage?: string;
  fieldError?: string;
  message?: ReactNode;
  errorMessage?: string;
  pollingError?: string;
  retryError?: string;
  updateFormProps?: Omit<ComponentProps<"form">, "children">;
  editButtonProps?: ButtonProps;
  closeEditButtonProps?: ButtonProps;
  deleteButtonProps?: ButtonProps;
  pollingRetryButtonProps?: ButtonProps;
  retryButtonProps?: ButtonProps;
  acceptButtonProps?: ButtonProps;
  undoDoneButtonProps?: ButtonProps;
  clarificationText?: string | null;
  /**
   * 聞き返しと返信のやり取り。1 件以上あれば「やり取り」として出し、聞き返し文の段落は
   * 出さない(同じ文が 2 回出ないため)。
   */
  messages?: CaptureThreadMessageView[];
  /** 返信を待っている聞き返しがあるか。true のときだけ、返信の欄を出す。 */
  canReply?: boolean;
  replyFormProps?: Omit<ComponentProps<"form">, "children">;
  replyPending?: boolean;
  /** 返信の欄のすぐ下に出す、送れなかった理由。 */
  replyError?: string;
  scenarioSummary?: string;
  scenarioAccepted?: boolean;
  scenarioDone?: boolean;
  /** 本文を書き換えられる状態か。false のときは、編集のアイコンを出さない。 */
  editable?: boolean;
  /** 本文を、入力欄にして書き換えている最中か。 */
  editing?: boolean;
  updatePending?: boolean;
  deletePending?: boolean;
  retryPending?: boolean;
  acceptPending?: boolean;
  acceptError?: string;
  undoDonePending?: boolean;
  undoDoneError?: string;
};

/**
 * 記録の詳細の画面。戻る、日時、状態、本文、やり取り、返信の欄、ピックアップ、反映先、
 * 削除の順に並べる。
 *
 * 本文は、四角い枠を付けずに文として出し、書き換えられる状態のときだけ、右に編集の
 * アイコンを置く。押すと、その場で入力欄になり、「閉じる」と「保存」を出す。
 * 完了した記録は、API が書き換えを許さないので、アイコンを出さない。
 * やり取りは、話し手と時刻を添えて、古い順に並べる。返信の欄は、やり取りのすぐ下に置き、
 * 返信を待っている間だけ出す。
 * 削除は、内容のすぐ下に、控えめな文字で置く(確認は、呼び出し側のモーダルが行う)。
 */
export function CaptureDetailEditorView({
  defaultValue,
  timeLabel,
  statusMessage,
  fieldError,
  message,
  errorMessage,
  pollingError,
  retryError,
  updateFormProps,
  editButtonProps,
  closeEditButtonProps,
  deleteButtonProps,
  pollingRetryButtonProps,
  retryButtonProps,
  acceptButtonProps,
  undoDoneButtonProps,
  clarificationText,
  messages = [],
  canReply = false,
  replyFormProps,
  replyPending = false,
  replyError,
  scenarioSummary,
  scenarioAccepted = false,
  scenarioDone = false,
  editable = false,
  editing = false,
  updatePending = false,
  deletePending = false,
  retryPending = false,
  acceptPending = false,
  acceptError,
  undoDonePending = false,
  undoDoneError,
}: CaptureDetailEditorViewProps) {
  const errorId = fieldError ? "capture-detail-raw-text-error" : undefined;
  const deleteErrorId = errorMessage
    ? "capture-detail-delete-error"
    : undefined;
  const supplement = editing ? "保存すると、記録し直す" : statusMessage;

  return (
    <article className="px-5 pb-[max(2rem,env(safe-area-inset-bottom))] pt-4 sm:px-8">
      <BackLink href={ROUTES.captures} label="記録" />
      <p className="mt-6 font-heading text-[22px] leading-none tracking-[0.03em] tabular-nums text-ink">
        {timeLabel}
      </p>

      {supplement ? (
        <p
          className={`mt-3 text-[13px] ${
            !editing && retryButtonProps ? "text-dusk" : "text-primary"
          }`}
          aria-live="polite"
        >
          {supplement}
        </p>
      ) : null}

      {pollingError ? (
        <div className="mt-4">
          <InlineError id="capture-detail-polling-error">
            {pollingError}
          </InlineError>
          <button
            {...pollingRetryButtonProps}
            type="button"
            aria-describedby="capture-detail-polling-error"
            className={`mt-1 pl-[26px] ${TEXT_BUTTON}`}
          >
            もう一度確認
          </button>
        </div>
      ) : null}

      {retryButtonProps ? (
        <div className="mt-4">
          {retryError ? <InlineError>{retryError}</InlineError> : null}
          <button
            {...retryButtonProps}
            type="button"
            disabled={retryPending}
            className={`${retryError ? "mt-1 pl-[26px]" : ""} ${TEXT_BUTTON}`}
          >
            {retryPending ? "開始しています" : "もう一度記録する"}
          </button>
        </div>
      ) : null}

      {editing ? (
        <form className="mt-6 grid gap-3" {...updateFormProps}>
          <Label htmlFor="capture-detail-raw-text" className="sr-only">
            記録の本文
          </Label>
          <Textarea
            id="capture-detail-raw-text"
            name="rawText"
            defaultValue={defaultValue}
            maxLength={2000}
            rows={8}
            aria-describedby={errorId}
            aria-invalid={fieldError ? true : undefined}
            className="min-h-56 resize-y rounded-xl border-line bg-leaf px-4 py-4 text-[17px] leading-[1.85] text-ink shadow-none focus-visible:border-primary focus-visible:ring-primary/20 aria-invalid:border-ink aria-invalid:ring-ink/20"
          />
          {fieldError ? (
            <InlineError id={errorId}>{fieldError}</InlineError>
          ) : null}
          <div className="flex justify-end gap-4">
            <button
              {...closeEditButtonProps}
              type="button"
              className="text-sm text-dusk outline-none hover:text-ink focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary"
            >
              閉じる
            </button>
            <button
              type="submit"
              disabled={updatePending}
              className={`font-medium ${TEXT_BUTTON}`}
            >
              {updatePending ? "保存しています" : "保存"}
            </button>
          </div>
        </form>
      ) : (
        <div className="mt-6 flex items-start justify-between gap-3">
          <p className="whitespace-pre-wrap break-words text-[17px] leading-[1.85] text-ink">
            {defaultValue}
          </p>
          {editable ? (
            <button
              {...editButtonProps}
              type="button"
              aria-label="本文を編集"
              className="mt-1 shrink-0 text-primary outline-none focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary"
            >
              <Pencil size={20} strokeWidth={1.5} aria-hidden="true" />
            </button>
          ) : null}
        </div>
      )}

      {message ? <div className="mt-3 text-sm text-dusk">{message}</div> : null}

      <CaptureThread
        messages={messages}
        clarificationText={clarificationText}
      />

      {canReply ? (
        <CaptureReplyForm
          formProps={replyFormProps}
          pending={replyPending}
          error={replyError}
        />
      ) : null}

      {scenarioSummary && !clarificationText ? (
        <section className="mt-8">
          <SectionHeading>ピックアップ</SectionHeading>
          <div
            className={`mt-4 grid gap-2 rounded-xl p-4 ${
              scenarioAccepted ? "" : "border border-dashed border-line"
            }`}
          >
            <p className="font-heading text-[17px] leading-7 text-ink">
              {scenarioSummary}
            </p>
            {scenarioAccepted ? (
              <p className="text-[13px] text-dusk">追加しました</p>
            ) : null}
            {scenarioDone ? (
              <p className="text-[13px] text-dusk">完了</p>
            ) : null}
            {acceptButtonProps ? (
              <div>
                {acceptError ? <InlineError>{acceptError}</InlineError> : null}
                <button
                  {...acceptButtonProps}
                  type="button"
                  disabled={acceptPending}
                  className={`mt-1 ${TEXT_BUTTON}`}
                >
                  {acceptPending ? "追加しています" : "追加する"}
                </button>
              </div>
            ) : null}
            {scenarioDone && undoDoneButtonProps ? (
              <div>
                {undoDoneError ? (
                  <InlineError>{undoDoneError}</InlineError>
                ) : null}
                <button
                  {...undoDoneButtonProps}
                  type="button"
                  disabled={undoDonePending}
                  className={`mt-1 ${TEXT_BUTTON}`}
                >
                  {undoDonePending ? "取り消しています" : "取り消す"}
                </button>
              </div>
            ) : null}
          </div>
        </section>
      ) : null}

      {scenarioAccepted && !clarificationText ? (
        <section className="mt-8">
          <SectionHeading>反映先</SectionHeading>
          <NavRow label="今日" icon={Sun} href={ROUTES.today} />
        </section>
      ) : null}

      <div className="mt-[26px]">
        {errorMessage ? (
          <div className="mb-3">
            <InlineError id={deleteErrorId}>{errorMessage}</InlineError>
          </div>
        ) : null}
        <button
          {...deleteButtonProps}
          type="button"
          disabled={deletePending}
          aria-describedby={deleteErrorId}
          className="text-sm text-dusk underline-offset-4 outline-none hover:text-ink hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50"
        >
          {deletePending ? "削除しています" : "削除"}
        </button>
      </div>
    </article>
  );
}

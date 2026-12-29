"use client";

import { useState, type ComponentProps, type ReactNode } from "react";

import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

import { CaptureSendButton } from "./capture-send-button";

type CaptureComposerViewProps = Omit<ComponentProps<"form">, "children"> & {
  defaultValue?: string;
  fieldError?: string;
  message?: ReactNode;
  pending?: boolean;
  submitDisabled?: boolean;
};

/**
 * 記録の入力パネル。本文の欄と、右下の送るアイコンのボタンを持つ。
 *
 * 送るボタンは、文字を入れたときだけ出す(`CaptureSendButton`)。送ったあとにフォームが
 * リセットされたら、ボタンも消す。
 *
 * @param props.defaultValue - 本文の初期値。送信に失敗したとき、入力を残すために使う。
 * @param props.fieldError - 本文の欄の下に出す、入力のエラー。
 * @param props.message - 入力の枠のすぐ上に出す、結果の文(「記録しました。」や、
 *   入力欄に結び付かない失敗)。枠の中に出すと、入力した文に見えるので、外に出す。
 * @param props.pending - 送信中か。
 * @param props.submitDisabled - 送れない状態か。
 */
export function CaptureComposerView({
  className,
  defaultValue,
  fieldError,
  message,
  pending = false,
  submitDisabled = false,
  onReset,
  ...formProps
}: CaptureComposerViewProps) {
  const errorId = fieldError ? "capture-raw-text-error" : undefined;
  const [hasText, setHasText] = useState(
    () => (defaultValue ?? "").trim().length > 0,
  );

  return (
    <div>
      {/* 結果の文は、入力の枠の外に出す。枠の中に出すと、入力した文に見えるため。
          外側の div は、文が無いときも置く。文と同時に足すと、読み上げられないことがある */}
      <div aria-live="polite">
        {message ? (
          <div className="px-1 pb-1.5 text-[13px] text-dusk">{message}</div>
        ) : null}
      </div>
      <form
        className={cn(
          "grid gap-2.5 rounded-2xl border border-line bg-leaf p-3",
          className,
        )}
        aria-label="新しい記録"
        {...formProps}
        onReset={(event) => {
          setHasText(false);
          onReset?.(event);
        }}
      >
        <Label htmlFor="capture-raw-text" className="sr-only">
          何を残しますか
        </Label>
        <Textarea
          id="capture-raw-text"
          name="rawText"
          defaultValue={defaultValue}
          placeholder="何を残しますか"
          maxLength={2000}
          rows={2}
          aria-describedby={errorId}
          aria-invalid={fieldError ? true : undefined}
          onInput={(event) =>
            setHasText(event.currentTarget.value.trim() !== "")
          }
          className="min-h-20 resize-none rounded-xl border-0 bg-transparent px-2 py-2 text-[1.0625rem] leading-7 text-ink shadow-none placeholder:text-dusk focus-visible:ring-0"
        />

        {fieldError ? (
          <p
            id={errorId}
            className="text-sm leading-5 text-destructive"
            role="alert"
          >
            {fieldError}
          </p>
        ) : null}

        <CaptureSendButton
          visible={hasText}
          pending={pending}
          disabled={submitDisabled}
          label="記録する"
          pendingLabel="記録しています"
        />
      </form>
    </div>
  );
}

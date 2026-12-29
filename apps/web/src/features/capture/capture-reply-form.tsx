"use client";

import { useState, type ComponentProps, type ReactNode } from "react";

import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

import { InlineError } from "./capture-detail-ui";
import { CaptureSendButton } from "./capture-send-button";

const REPLY_ERROR_ID = "capture-detail-reply-error";

/**
 * 聞き返しへの返信の入力パネル。返信の欄と、右下の送るボタンを持つ。
 *
 * 記録の入力パネルと同じ形にする。どちらも「書いて送る」操作で、送り方を覚え直さなくて
 * 済むようにするため。上限の 500 文字は、API の上限に合わせる。送れなかった理由は、
 * パネルのすぐ下に出す(中に出すと、入力した文に見えるため)。送信中は、ボタンを
 * 押せなくする(2 回送ると、2 回目は 409 になるため)。
 *
 * @param props.formProps - フォームに渡す props(`onSubmit` など)。
 * @param props.pending - 送信中か。
 * @param props.error - パネルの下に出す、送れなかった理由。
 */
export function CaptureReplyForm({
  formProps,
  pending = false,
  error,
}: {
  formProps?: Omit<ComponentProps<"form">, "children">;
  pending?: boolean;
  error?: string;
}): ReactNode {
  const errorId = error ? REPLY_ERROR_ID : undefined;
  const [hasText, setHasText] = useState(false);

  return (
    <form className="mt-6 grid gap-2" {...formProps}>
      <div
        data-slot="capture-reply-panel"
        className="grid gap-1 rounded-2xl border border-line bg-leaf p-3 focus-within:border-primary"
      >
        <Label htmlFor="capture-detail-reply" className="sr-only">
          返信を書く
        </Label>
        <Textarea
          id="capture-detail-reply"
          name="body"
          placeholder="返信を書く"
          maxLength={500}
          rows={2}
          aria-describedby={errorId}
          onInput={(event) =>
            setHasText(event.currentTarget.value.trim() !== "")
          }
          className="min-h-16 resize-none rounded-xl border-0 bg-transparent px-2 py-2 text-[1.0625rem] leading-7 text-ink shadow-none placeholder:text-dusk focus-visible:ring-0"
        />
        <CaptureSendButton
          visible={hasText}
          pending={pending}
          label="送る"
          pendingLabel="送っています"
        />
      </div>
      {error ? <InlineError id={errorId}>{error}</InlineError> : null}
    </form>
  );
}

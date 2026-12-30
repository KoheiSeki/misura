"use client";

import {
  type FormEvent,
  startTransition,
  useActionState,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import { callAction } from "@/lib/api/call-action";

import { createCaptureAction } from "./actions";
import { initialCreateCaptureActionState } from "./capture-action-state";
import type { CreateCaptureActionState } from "./capture-action-state";
import { CaptureComposerView } from "./capture-composer-view";
import { createIdempotencyKeyManager } from "./idempotency-key-manager";

const SUCCESS_MESSAGE_MS = 4000;

/**
 * 記録の入力。送信と、結果の文を持つ。表示は `CaptureComposerView` に任せる。
 *
 * 成功の文は、数秒で消す。記録は一覧に出るので、残しておくと、次に書くときの邪魔に
 * なるため。失敗の文は、次に送るまで残す。気づかないうちに消えると、記録できたと
 * 思い違いをするため。
 */
export function CaptureComposer() {
  const [idempotencyKeyManager] = useState(createIdempotencyKeyManager);
  const formRef = useRef<HTMLFormElement>(null);
  const createWithIdempotencyKey = useCallback(
    async (
      previousState: CreateCaptureActionState,
      formData: FormData,
    ): Promise<CreateCaptureActionState> => {
      idempotencyKeyManager.applyTo(formData);
      return callAction(() => createCaptureAction(previousState, formData));
    },
    [idempotencyKeyManager],
  );
  const [state, formAction, pending] = useActionState(
    createWithIdempotencyKey,
    initialCreateCaptureActionState,
  );

  // 出す時間を過ぎた結果。次に送ると state が新しくなるので、また文が出る
  const [expiredState, setExpiredState] = useState<CreateCaptureActionState>();

  useEffect(() => {
    if (state.status !== "success") {
      return;
    }

    formRef.current?.reset();
    idempotencyKeyManager.reset();
    const timer = setTimeout(() => setExpiredState(state), SUCCESS_MESSAGE_MS);
    return () => clearTimeout(timer);
  }, [idempotencyKeyManager, state]);

  // form の action に渡すと、失敗しても、送ったあとに React が欄を空にし、書いた内容が
  // 消える。それを避けるため、onSubmit から送る。成功したときは、上の effect で空にする
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formData = new FormData(event.currentTarget);
    startTransition(() => formAction(formData));
  }

  return (
    <CaptureComposerView
      ref={formRef}
      onSubmit={handleSubmit}
      pending={pending}
      fieldError={
        state.status === "error" ? state.fieldErrors?.rawText : undefined
      }
      message={
        state.status === "idle" || state === expiredState
          ? undefined
          : state.message
      }
    />
  );
}

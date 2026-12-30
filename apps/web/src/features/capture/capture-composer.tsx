"use client";

import {
  useActionState,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import { callAction } from "@/lib/api/call-action";
import { submitKeepingInput } from "@/lib/submit-keeping-input";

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

  return (
    <CaptureComposerView
      ref={formRef}
      onSubmit={submitKeepingInput(formAction)}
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

"use client";

import { useState, useTransition } from "react";

import type { ActionState } from "@/lib/action-state";

import { callAction } from "./call-action";

/** ボタンから呼ぶ操作の、実行の関数と、今の状態。 */
export type ActionRunner<TArgs extends unknown[]> = {
  /** 操作を実行する。引数は、そのまま Server Action に渡る。実行中は、何もしない。 */
  run: (...args: TArgs) => void;
  /** 実行中か。 */
  pending: boolean;
  /** 前の実行が失敗したときに、画面に出す文。もう一度実行すると消える。 */
  error: string | undefined;
};

/**
 * ボタンから Server Action を呼び、実行中かどうかと、失敗の文を持つ。
 *
 * 操作ごとに同じ流れ(前の失敗を消す、呼ぶ、失敗なら文を持つ、成功なら画面に映す)を
 * 書かないための hook。通信が切れたときの扱いは `callAction` に任せる。フォームは、
 * 入力欄ごとのエラーがあるので、`useActionState` を使う。
 *
 * @param action - 呼ぶ Server Action。
 * @param onSuccess - 成功したときに、結果を画面に映す関数。成功するとほかの画面へ
 *   移る操作では、渡さない。
 * @returns 実行の関数と、今の状態。
 */
export function useActionRunner<TArgs extends unknown[], TData>(
  action: (...args: TArgs) => Promise<ActionState<TData>>,
  onSuccess?: (data: TData) => void,
): ActionRunner<TArgs> {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string>();

  function run(...args: TArgs) {
    if (pending) {
      return;
    }

    setError(undefined);
    startTransition(async () => {
      const result = await callAction(() => action(...args));
      if (result.status === "error") {
        setError(result.message);
        return;
      }
      if (result.status === "success") {
        onSuccess?.(result.data);
      }
    });
  }

  return { run, pending, error };
}

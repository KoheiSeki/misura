import { unstable_rethrow } from "next/navigation";

import type { ActionState } from "@/lib/action-state";

import { toActionErrorState } from "./action-error";

/**
 * 画面から Server Action を呼び、通信が切れたときも、エラーの状態で返す。
 *
 * API の失敗は action が状態で返すが、画面とサーバーの間の通信が切れると、呼び出しが
 * 例外になる。受け止めないと、画面全体がエラーになり、書いた内容も消えるため、ここで
 * 状態に直す。ログインへの redirect と notFound も例外で届くので、それは Next に渡す。
 *
 * @param action - Server Action を呼ぶ関数。
 * @returns action の結果。呼び出しが失敗したときは、通信の失敗の文を持つエラー。
 */
export async function callAction<TData, TFieldErrors>(
  action: () => Promise<ActionState<TData, TFieldErrors>>,
): Promise<ActionState<TData, TFieldErrors>> {
  try {
    return await action();
  } catch (error) {
    unstable_rethrow(error);
    return toActionErrorState({ kind: "network", message: String(error) });
  }
}

import { type FormEvent, startTransition } from "react";

/**
 * 失敗しても書いた内容が消えないように、フォームを送る `onSubmit` を作る。
 *
 * form の `action` に渡すと、失敗しても、送ったあとに React が欄を元の値に戻し、書いた
 * 内容が消える。それを避けるため、`onSubmit` から送る。成功したときに欄を空にするか、
 * 閉じるかは、画面ごとに違うので、呼び出し側で行う。
 *
 * @param formAction - `useActionState` が返す、フォームを送る関数。
 * @returns form の `onSubmit` に渡す関数。
 */
export function submitKeepingInput(formAction: (formData: FormData) => void) {
  return (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formData = new FormData(event.currentTarget);
    startTransition(() => formAction(formData));
  };
}

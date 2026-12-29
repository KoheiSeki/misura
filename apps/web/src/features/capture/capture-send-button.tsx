import type { ReactNode } from "react";
import { ArrowUp, LoaderCircle } from "lucide-react";

import { Button } from "@/components/ui/button";

/**
 * 入力パネルの右下に置く、送るボタン。記録の入力と、聞き返しへの返信で使う。
 *
 * 文字ではなく、上向きの矢印のアイコンにする。文字を入れたときだけ出して、何も書いて
 * いないときは、何も置かない(押せない部品を見せないため)。そのときも同じ高さを空けて、
 * パネルの大きさを変えない。送信中は、アイコンを回る輪にして、押せなくする。
 *
 * @param props.visible - 文字が入っていて、ボタンを出すか。送信中は、false でも出す。
 * @param props.pending - 送信中か。
 * @param props.disabled - 送れない状態か。
 * @param props.label - 読み上げで伝える、ボタンの名前。
 * @param props.pendingLabel - 送信中の、ボタンの名前。
 */
export function CaptureSendButton({
  visible,
  pending = false,
  disabled = false,
  label,
  pendingLabel,
}: {
  visible: boolean;
  pending?: boolean;
  disabled?: boolean;
  label: string;
  pendingLabel: string;
}): ReactNode {
  return (
    <div className="flex min-h-9 justify-end">
      {visible || pending ? (
        <Button
          type="submit"
          disabled={pending || disabled}
          aria-label={pending ? pendingLabel : label}
          className="size-9 rounded-lg bg-primary p-0 text-white hover:bg-primary/90"
        >
          {pending ? (
            <LoaderCircle
              size={20}
              strokeWidth={1.5}
              aria-hidden="true"
              className="size-5 animate-spin motion-reduce:animate-none"
            />
          ) : (
            <ArrowUp strokeWidth={1.5} aria-hidden="true" className="size-5" />
          )}
        </Button>
      ) : null}
    </div>
  );
}

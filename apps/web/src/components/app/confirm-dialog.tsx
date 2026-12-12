"use client";

import type { ReactNode } from "react";
import { Dialog } from "radix-ui";

type ConfirmDialogProps = {
  open: boolean;
  title: string;
  description: string;
  confirmLabel: string;
  onConfirm: () => void;
  onClose: () => void;
};

/**
 * 削除などの確認の、モーダル。画面の中央に出し、背景を暗くする(黒の 45%)。
 *
 * 影は使わず、枠(Line)で浮かせる。ボタンは、「閉じる」(枠)と、確認のボタン(Primary)の
 * 2 つ。確認のボタンの言葉は、起きることをそのまま書く(「削除」など)。Esc キーと背景の
 * 押下でも閉じる。フォーカスは、開いている間、中に閉じ込める(radix の `Dialog`)。
 *
 * @param props.open - 開いているか。
 * @param props.title - 題(「この記録を削除」など)。
 * @param props.description - 起きることの説明(「戻せない」など)。
 * @param props.confirmLabel - 確認のボタンの言葉。
 * @param props.onConfirm - 確認のボタンを押したとき。
 * @param props.onClose - 閉じたとき(閉じるボタン、Esc、背景の押下)。
 */
export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  onConfirm,
  onClose,
}: ConfirmDialogProps): ReactNode {
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-ink/45" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[calc(100vw-2.5rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 rounded-2xl border border-line bg-leaf p-5 outline-none">
          <Dialog.Title className="font-heading text-[19px] leading-snug text-ink">
            {title}
          </Dialog.Title>
          <Dialog.Description className="mt-2 text-sm leading-6 text-dusk">
            {description}
          </Dialog.Description>
          <div className="mt-6 flex justify-end gap-3">
            <button
              type="button"
              onClick={onClose}
              className="h-10 rounded-lg border border-line px-5 text-sm text-ink outline-none hover:bg-soft focus-visible:ring-2 focus-visible:ring-primary"
            >
              閉じる
            </button>
            <button
              type="button"
              onClick={onConfirm}
              className="h-10 rounded-lg bg-primary px-5 text-sm font-medium text-white outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2"
            >
              {confirmLabel}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

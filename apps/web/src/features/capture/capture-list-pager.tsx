"use client";

import { useCallback, useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { callAction } from "@/lib/api/call-action";

import { listCapturesAction } from "./actions";
import { CaptureList, type CaptureListItemView } from "./capture-list";
import { isCaptureProcessing } from "./capture-processing-status";
import { mapCaptureResponsesToListItemViews } from "./map-capture-to-list-item";
import { useCapturePolling } from "./use-capture-polling";

type CaptureListPagerProps = {
  initialItems: CaptureListItemView[];
  initialNextCursor: string | null;
  initialHasNextPage: boolean;
};

export function CaptureListPager({
  initialItems,
  initialNextCursor,
  initialHasNextPage,
}: CaptureListPagerProps) {
  const [items, setItems] = useState<CaptureListItemView[]>(initialItems);
  const [nextCursor, setNextCursor] = useState<string | null>(
    initialNextCursor,
  );
  const [hasNextPage, setHasNextPage] = useState<boolean>(initialHasNextPage);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const processingIds = items
    .filter(({ status }) => isCaptureProcessing(status))
    .map(({ id }) => id);
  const handlePolledCapture = useCallback(
    (capture: { id: string; rawText: string; status: string }) => {
      setItems((current) =>
        current.map((item) =>
          item.id === capture.id
            ? {
                ...item,
                rawText: capture.rawText,
                status: capture.status,
              }
            : item,
        ),
      );
    },
    [],
  );
  const { error: pollingError, retryPolling } = useCapturePolling({
    captureIds: processingIds,
    onCapture: handlePolledCapture,
  });

  function handleLoadMore() {
    if (pending || !hasNextPage || !nextCursor) {
      return;
    }

    setError(null);

    startTransition(async () => {
      const result = await callAction(() => listCapturesAction(nextCursor));
      if (result.status === "error") {
        setError(result.message);
        return;
      }

      if (result.status !== "success") {
        return;
      }

      const newItems = mapCaptureResponsesToListItemViews(result.data.data);

      setItems((current) => {
        const existingIds = new Set(current.map(({ id }) => id));

        return [
          ...current,
          ...newItems.filter(({ id }) => !existingIds.has(id)),
        ];
      });

      setNextCursor(result.data.meta.nextCursor);
      setHasNextPage(result.data.meta.hasNextPage);
    });
  }

  return (
    <div>
      <CaptureList items={items} />

      {pollingError ? (
        <div className="mt-5 text-center">
          <p
            id="capture-list-polling-error"
            className="text-sm text-destructive"
            role="alert"
          >
            {pollingError}
          </p>
          <Button
            type="button"
            variant="ghost"
            onClick={retryPolling}
            aria-describedby="capture-list-polling-error"
            className="mt-2 text-primary"
          >
            もう一度確認
          </Button>
        </div>
      ) : null}

      {error ? (
        <p
          id="capture-list-load-more-error"
          className="mt-5 text-center text-sm text-destructive"
          role="alert"
        >
          {error}
        </p>
      ) : null}

      {hasNextPage ? (
        <div className="flex justify-center py-6">
          <Button
            type="button"
            variant="outline"
            onClick={handleLoadMore}
            disabled={pending}
            aria-describedby={
              error ? "capture-list-load-more-error" : undefined
            }
            className="h-11 rounded-full border-line bg-leaf px-6 text-ink hover:text-primary"
          >
            {pending ? "読み込んでいます" : "さらに表示"}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

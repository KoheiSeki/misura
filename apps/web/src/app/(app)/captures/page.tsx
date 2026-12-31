import { ReactNode, Suspense } from "react";
import { CapturePageFrame } from "@/features/capture/capture-page-frame";
import { CaptureComposer } from "@/features/capture/capture-composer";
import { CaptureListSkeleton } from "@/features/capture/capture-list-skeleton";
import { formatJstDateLabel } from "@/lib/date-time";
import { CaptureListSection } from "@/features/capture/capture-list-section";
import { CaptureSearchForm } from "@/features/capture/capture-search-form";
import { parseCaptureSearchParams } from "@/features/capture/capture-search-params";
import { CaptureSearchPending } from "@/features/capture/capture-search-pending";
import { CaptureSearchResultsSection } from "@/features/capture/capture-search-results-section";
import { requireUser } from "@/lib/auth/require-user";

type CapturePageProps = {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
};

export default async function CapturePage({
  searchParams,
}: CapturePageProps): Promise<ReactNode> {
  await requireUser();
  const search = parseCaptureSearchParams(await searchParams);

  return (
    <CapturePageFrame
      dateLabel={formatJstDateLabel()}
      composer={<CaptureComposer />}
      search={<CaptureSearchForm defaultQuery={search?.q ?? ""} />}
    >
      {search ? (
        <Suspense key={search.q} fallback={<CaptureSearchPending />}>
          <CaptureSearchResultsSection q={search.q} />
        </Suspense>
      ) : (
        <Suspense fallback={<CaptureListSkeleton />}>
          <CaptureListSection />
        </Suspense>
      )}
    </CapturePageFrame>
  );
}

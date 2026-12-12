import { CaptureListSkeleton } from "@/features/capture/capture-list-skeleton";

export default function CapturesLoading() {
  return (
    <section className="mx-auto w-full max-w-2xl px-5 pb-32 pt-6 sm:px-8">
      <CaptureListSkeleton />
    </section>
  );
}

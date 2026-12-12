const ROW_COUNT = 3;

/**
 * 記録の一覧を読み込んでいるあいだの骨格。糸(縦の線)と、節(点)を 3 つ、Thread の色で出す。
 *
 * グレーの四角は使わない。動きは、ゆっくりした明るさの変化 1 つだけで、動きを減らす設定の
 * ときは止まる。
 */
export function CaptureListSkeleton() {
  return (
    <div aria-busy="true" aria-label="記録を読み込んでいます">
      <div className="relative" aria-hidden="true">
        <span className="absolute bottom-0 left-[0.42rem] top-0 w-px bg-thread" />
        {Array.from({ length: ROW_COUNT }, (_, index) => (
          <div
            key={index}
            className="relative grid min-h-16 grid-cols-[1.15rem_minmax(0,1fr)] gap-3 py-4"
          >
            <span className="mt-1.5 size-2.5 animate-pulse justify-self-center rounded-full bg-thread ring-4 ring-field motion-reduce:animate-none" />
          </div>
        ))}
      </div>
      <span className="sr-only">記録を読み込んでいます</span>
    </div>
  );
}

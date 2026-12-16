export function KpiSkeletonGrid({ count = 4 }: { count?: number }) {
  return (
    <div
      role="status"
      aria-label="Loading metrics"
      className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4"
    >
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs"
        >
          <div className="h-3 w-24 animate-pulse rounded bg-[#eae3d7]" />
          <div className="mt-3 h-8 w-16 animate-pulse rounded bg-[#eae3d7]" />
          <div className="mt-2 h-3 w-32 animate-pulse rounded bg-[#f3efe8]" />
        </div>
      ))}
    </div>
  );
}

export function TableSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div
      role="status"
      aria-label="Loading records"
      className="overflow-hidden rounded-2xl border border-[#e5ded1] bg-[#fffdf9] shadow-2xs"
    >
      <div className="border-b border-[#e5ded1] bg-[#f3efe8] px-4 py-3">
        <div className="h-4 w-48 animate-pulse rounded bg-[#dfd6c7]" />
      </div>
      <div className="divide-y divide-[#eee8dc]">
        {Array.from({ length: rows }).map((_, idx) => (
          <div key={idx} className="flex items-center justify-between gap-4 px-4 py-3.5">
            <div className="space-y-2">
              <div className="h-4 w-44 animate-pulse rounded bg-[#eae3d7]" />
              <div className="h-3 w-64 animate-pulse rounded bg-[#f3efe8]" />
            </div>
            <div className="h-6 w-20 animate-pulse rounded-full bg-[#efeaf7]" />
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Loading() {
  return (
    <div role="status" className="space-y-3">
      <span className="sr-only">Đang tải…</span>
      {[40, 160, 220].map((height) => (
        <div key={height} style={{ height }} className="animate-pulse rounded-lg bg-soft" />
      ))}
    </div>
  );
}

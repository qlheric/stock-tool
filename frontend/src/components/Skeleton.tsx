// 骨架屏组件（加载占位，shimmer 动画见 index.css .skeleton）
export function SkeletonCard({ rows = 3 }: { rows?: number }) {
  return (
    <div className="panel skeleton-card">
      <div className="skeleton skeleton-title" />
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          className="skeleton skeleton-line"
          style={{ marginTop: 10, width: `${Math.max(45, 100 - i * 16)}%` }}
        />
      ))}
    </div>
  )
}

export function SkeletonGrid({ count = 6, columns = 'grid-3' }: { count?: number; columns?: string }) {
  return (
    <div className={columns}>
      {Array.from({ length: count }).map((_, i) => (
        <SkeletonCard key={i} />
      ))}
    </div>
  )
}

export function SkeletonList({ rows = 5 }: { rows?: number }) {
  return (
    <div className="panel skeleton-card">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skeleton-row" style={{ marginBottom: 12 }}>
          <div className="skeleton skeleton-circle" />
          <div className="skeleton-flex-1">
            <div className="skeleton skeleton-line" style={{ width: '60%' }} />
            <div className="skeleton skeleton-line" style={{ width: '35%', marginTop: 8, height: 11 }} />
          </div>
        </div>
      ))}
    </div>
  )
}

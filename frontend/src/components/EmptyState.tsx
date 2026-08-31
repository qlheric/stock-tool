// 空状态组件（无数据引导，样式见 styles/state.css .empty-state）
interface EmptyStateProps {
  icon?: string
  title?: string
  desc?: string
  action?: string
  onAction?: () => void
}

export function EmptyState({
  icon = '📭',
  title = '暂无数据',
  desc = '',
  action,
  onAction,
}: EmptyStateProps) {
  return (
    <div className="empty-state">
      <div className="empty-icon">{icon}</div>
      <div className="empty-title">{title}</div>
      {desc && <div className="empty-desc">{desc}</div>}
      {action && onAction && (
        <button className="empty-action" onClick={onAction}>
          {action}
        </button>
      )}
    </div>
  )
}

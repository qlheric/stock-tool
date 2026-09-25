// ErrorBoundary：子组件运行期异常不炸整页（ReportPage E3Dashboard 防御，9-09）
import { Component, type ReactNode } from 'react'

interface Props {
  children: ReactNode
  fallback?: ReactNode
}

interface State {
  hasError: boolean
}

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false }

  static getDerivedStateFromError(): State {
    return { hasError: true }
  }

  componentDidCatch(err: unknown): void {
    console.error('[ErrorBoundary] 子组件异常:', err)
  }

  render(): ReactNode {
    if (this.state.hasError) {
      return this.props.fallback ?? (
        <div className="panel empty-state mt-2">
          <div className="empty-title">该模块加载失败</div>
          <div className="empty-desc">不影响复盘其他内容，请刷新重试或稍后再看。</div>
        </div>
      )
    }
    return this.props.children
  }
}

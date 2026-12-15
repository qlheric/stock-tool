import { useEffect, useState } from 'react'
import MarketOverview from './components/MarketOverview'
import StockPage from './components/StockPage'
import ScreenerPage from './components/ScreenerPage'
import AlertPage from './components/AlertPage'
import BacktestPage from './components/BacktestPage'
import ReportPage from './components/ReportPage'
import WatchPage from './components/WatchPage'
import SimPage from './components/SimPage'
import IndexChartPage from './components/IndexChartPage'
import RiskPage from './components/RiskPage'
import TrapPage from './components/TrapPage'
import JournalPage from './components/JournalPage'
import StockCardPage from './components/StockCardPage'
import DashboardToday from './components/DashboardToday'
import RedconFrame, { REDCON_L0, REDCON_L1, type L1Key } from './components/RedconFrame'

type View =
  // 红客观察视图（beta3 新入口）：L0 主屏 + 4 条 L1 子页，见 components/RedconFrame.tsx
  | { kind: 'l0' }
  | { kind: 'l1'; page: L1Key }
  | { kind: 'market' }
  | { kind: 'screener' }
  | { kind: 'alerts' }
  | { kind: 'backtest' }
  | { kind: 'report' }
  | { kind: 'watch' }
  | { kind: 'sim' }
  | { kind: 'risk' }
  | { kind: 'trap' }
  | { kind: 'journal' }
  | { kind: 'stockcard' }
  | { kind: 'dashboard' }
  | { kind: 'stock'; code: string }
  | { kind: 'index'; code: string }

function AuthGate({ onAuthed }: { onAuthed: () => void }) {
  const [token, setToken] = useState('')
  const [checking, setChecking] = useState(true)

  useEffect(() => {
    // 已有 token，直接通过
    try {
      if (localStorage.getItem('stockpulse_token')) {
        onAuthed()
        return
      }
    } catch { /* ignore */ }
    // 无 token：探测后端是否启用鉴权（health 豁免鉴权，用 overview 探测）
    let cancelled = false
    fetch('/api/v1/market/overview')
      .then((r) => {
        if (r.status === 401) {
          // 需要鉴权，显示输入框
          if (!cancelled) setChecking(false)
        } else {
          // 未启用鉴权，直接通过
          if (!cancelled) onAuthed()
        }
      })
      .catch(() => {
        // 网络错误等，允许进入（页面会显示错误）
        if (!cancelled) onAuthed()
      })
    return () => {
      cancelled = true
    }
  }, [onAuthed])

  const submit = () => {
    if (!token.trim()) return
    try {
      localStorage.setItem('stockpulse_token', token.trim())
    } catch { /* ignore */ }
    onAuthed()
  }

  if (checking) {
    return (
      <div className="page loading pt-120">
        <div className="loader" />
        <p>正在连接…</p>
      </div>
    )
  }

  return (
    <div className="page maxw-420 pt-120">
      <div className="panel">
        <h3 className="panel-title">🔒 访问口令</h3>
        <p className="muted text-md mb-3">
          本工具已启用访问保护，请输入访问口令后继续。
        </p>
        <input
          className="auth-input"
          type="password"
          value={token}
          placeholder="请输入访问口令"
          onChange={(e) => setToken(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && submit()}
          autoFocus
        />
        <button className="run-btn mt-3 w-full" onClick={submit}>
          进入
        </button>
      </div>
    </div>
  )
}

function App() {
  // 支持 URL 直达：?index=000001 / ?stock=600519 / ?view=report
  const params = new URLSearchParams(window.location.search)
  const v = params.get('view')
  // 红客观察视图走独立入口；老页面 `?view=xxx` 直达逻辑**原样保留**（20 页照旧可达）
  const REDCON_VIEWS: Record<string, View> = {
    l0: { kind: 'l0' },
    // ⚠️ 必须显式列出：老代码里 `market` **没有自己的分支**，一直靠三元链末尾的 fallback 到达；
    // 本轮把 fallback 改成 l0 后，`?view=market` 会掉进 l0（R295 回归脚本当场抓到）⇒ 在此补回。
    market: { kind: 'market' },
    events: { kind: 'l1', page: 'events' },
    taskchain: { kind: 'l1', page: 'taskchain' },
    decisions: { kind: 'l1', page: 'decisions' },
    research: { kind: 'l1', page: 'research' },
    // 2026-10-12 DSH 加：风控心跳面板（R1，?view=heartbeat）—— 与上四条同一 iframe 通道
    heartbeat: { kind: 'l1', page: 'heartbeat' },
  }
  // 2026-12-16 前端清理（Antigravity 交叉审计方案）：11 个旧定位页下线，老 ?view= 名字重定向回首页
  const DEPRECATED_VIEWS = new Set([
    'e3', 'e3guide', 'morning', 'tail', 'dragon', 'rebound', 'etf', 'struct', 'knowledge', 'ultimate', 'shadow',
  ])
  const VIEW_BY_NAME: Record<string, View> = {
    report: { kind: 'report' }, screener: { kind: 'screener' }, alerts: { kind: 'alerts' },
    backtest: { kind: 'backtest' }, watch: { kind: 'watch' }, sim: { kind: 'sim' },
    risk: { kind: 'risk' }, trap: { kind: 'trap' }, journal: { kind: 'journal' },
    stockcard: { kind: 'stockcard' }, dashboard: { kind: 'dashboard' },
  }
  const initView: View =
    (v ? REDCON_VIEWS[v] : undefined) ??
    (v ? VIEW_BY_NAME[v] : undefined) ??
    (params.get('index')
      ? { kind: 'index', code: params.get('index')! }
      : params.get('stock')
        ? { kind: 'stock', code: params.get('stock')! }
        : { kind: 'market' })
  if (v && DEPRECATED_VIEWS.has(v)) {
    try { window.history.replaceState(null, '', window.location.pathname) } catch { /* ignore */ }
  }
  const [view, setView] = useState<View>(initView)
  const [authed, setAuthed] = useState(false)

  // 鉴权门禁：未通过前不渲染任何业务页面
  if (!authed) {
    return <AuthGate onAuthed={() => setAuthed(true)} />
  }

  // 红客观察视图（beta3）：L0 主屏 + 4 条 L1，豆包原型经 public/redcon/ 以 iframe 原样承载
  if (view.kind === 'l0' || view.kind === 'l1') {
    return (
      <RedconFrame
        file={view.kind === 'l0' ? REDCON_L0 : REDCON_L1[view.page]}
        isHome={view.kind === 'l0'}
        onHome={() => setView({ kind: 'l0' })}
        onClassic={() => setView({ kind: 'market' })}
        onHeartbeat={() => setView({ kind: 'l1', page: 'heartbeat' })}
      />
    )
  }
  if (view.kind === 'stock') {
    return <StockPage code={view.code} onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'index') {
    return <IndexChartPage code={view.code} onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'screener') {
    return (
      <ScreenerPage
        onPick={(code) => (code ? setView({ kind: 'stock', code }) : setView({ kind: 'market' }))}
      />
    )
  }
  if (view.kind === 'alerts') {
    return <AlertPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'backtest') {
    return <BacktestPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'report') {
    return (
      <ReportPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'watch') {
    return (
      <WatchPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'sim') {
    return (
      <SimPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'risk') {
    return (
      <RiskPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'trap') {
    return (
      <TrapPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'journal') {
    return <JournalPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'stockcard') {
    return <StockCardPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'dashboard') {
    return <DashboardToday onBack={() => setView({ kind: 'market' })} />
  }
  return (
    <div className="page">
      <MarketOverview
        onPick={(code) => setView({ kind: 'stock', code })}
        onIndexPick={(code) => setView({ kind: 'index', code })}
        onScreener={() => setView({ kind: 'screener' })}
        onAlerts={() => setView({ kind: 'alerts' })}
        onBacktest={() => setView({ kind: 'backtest' })}
        onReport={() => setView({ kind: 'report' })}
        onWatch={() => setView({ kind: 'watch' })}
        onSim={() => setView({ kind: 'sim' })}
        onRisk={() => setView({ kind: 'risk' })}
        onTrap={() => setView({ kind: 'trap' })}
        onJournal={() => setView({ kind: 'journal' })}
        onStockCard={() => setView({ kind: 'stockcard' })}
        onDashboard={() => setView({ kind: 'dashboard' })}
      />
      <footer className="footer">本工具仅供学习研究，不构成投资建议 · 数据来源：新浪/腾讯/东财/乐咕/百度</footer>
    </div>
  )
}

export default App

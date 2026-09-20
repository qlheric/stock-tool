import { useEffect, useState } from 'react'
import MarketOverview from './components/MarketOverview'
import StockPage from './components/StockPage'
import ScreenerPage from './components/ScreenerPage'
import AlertPage from './components/AlertPage'
import BacktestPage from './components/BacktestPage'
import ReportPage from './components/ReportPage'
import WatchPage from './components/WatchPage'
import SimPage from './components/SimPage'
import MorningPage from './components/MorningPage'
import TailPage from './components/TailPage'
import MicroDragonPage from './components/MicroDragonPage'
import ReboundPage from './components/ReboundPage'
import EtfPage from './components/EtfPage'
import IndexChartPage from './components/IndexChartPage'
import RiskPage from './components/RiskPage'
import MarketStructPage from './components/MarketStructPage'
import TrapPage from './components/TrapPage'
import KnowledgePage from './components/KnowledgePage'
import JournalPage from './components/JournalPage'
import StockCardPage from './components/StockCardPage'
import E3Dashboard from './components/E3Dashboard'

type View =
  | { kind: 'market' }
  | { kind: 'screener' }
  | { kind: 'alerts' }
  | { kind: 'backtest' }
  | { kind: 'report' }
  | { kind: 'watch' }
  | { kind: 'sim' }
  | { kind: 'morning' }
  | { kind: 'tail' }
  | { kind: 'dragon' }
  | { kind: 'rebound' }
  | { kind: 'etf' }
  | { kind: 'risk' }
  | { kind: 'struct' }
  | { kind: 'trap' }
  | { kind: 'knowledge' }
  | { kind: 'journal' }
  | { kind: 'stockcard' }
  | { kind: 'e3' }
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
  const initView: View = v === 'e3'
    ? { kind: 'e3' }
    : v === 'report'
    ? { kind: 'report' }
    : v === 'screener'
      ? { kind: 'screener' }
      : v === 'alerts'
        ? { kind: 'alerts' }
        : v === 'backtest'
          ? { kind: 'backtest' }
          : v === 'watch'
            ? { kind: 'watch' }
            : v === 'sim'
              ? { kind: 'sim' }
              : v === 'morning'
                ? { kind: 'morning' }
                : v === 'tail'
                  ? { kind: 'tail' }
                  : v === 'dragon'
                    ? { kind: 'dragon' }
                    : v === 'rebound'
                      ? { kind: 'rebound' }
                      : v === 'etf'
                        ? { kind: 'etf' }
                        : v === 'risk'
                          ? { kind: 'risk' }
                          : v === 'struct'
                            ? { kind: 'struct' }
                            : v === 'trap'
                              ? { kind: 'trap' }
                              : v === 'knowledge'
                                ? { kind: 'knowledge' }
                                : v === 'journal'
                                  ? { kind: 'journal' }
                                  : v === 'stockcard'
                                    ? { kind: 'stockcard' }
                                    : params.get('index')
                                      ? { kind: 'index', code: params.get('index')! }
                                      : params.get('stock')
                                        ? { kind: 'stock', code: params.get('stock')! }
                                        : { kind: 'market' }
  const [view, setView] = useState<View>(initView)
  const [authed, setAuthed] = useState(false)

  // 鉴权门禁：未通过前不渲染任何业务页面
  if (!authed) {
    return <AuthGate onAuthed={() => setAuthed(true)} />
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
        onDragon={() => setView({ kind: 'dragon' })}
        onRebound={() => setView({ kind: 'rebound' })}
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
        onTail={() => setView({ kind: 'tail' })}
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
  if (view.kind === 'morning') {
    return (
      <MorningPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'tail') {
    return (
      <TailPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'dragon') {
    return (
      <MicroDragonPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'rebound') {
    return (
      <ReboundPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'etf') {
    return <EtfPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'risk') {
    return (
      <RiskPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'struct') {
    return (
      <MarketStructPage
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
  if (view.kind === 'knowledge') {
    return <KnowledgePage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'journal') {
    return <JournalPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'stockcard') {
    return <StockCardPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'e3') {
    // 三线达标仪表盘 v2（进化理想）：三线胜率进度 + 环境总览 + 环境×三线矩阵 + 成本后 E(R)
    return (
      <div className="page">
        <button className="back-btn" onClick={() => setView({ kind: 'market' })}>← 大盘</button>
        <E3Dashboard />
      </div>
    )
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
        onMorning={() => setView({ kind: 'morning' })}
        onTail={() => setView({ kind: 'tail' })}
        onDragon={() => setView({ kind: 'dragon' })}
        onRebound={() => setView({ kind: 'rebound' })}
        onEtf={() => setView({ kind: 'etf' })}
        onRisk={() => setView({ kind: 'risk' })}
        onStruct={() => setView({ kind: 'struct' })}
        onTrap={() => setView({ kind: 'trap' })}
        onKnowledge={() => setView({ kind: 'knowledge' })}
        onJournal={() => setView({ kind: 'journal' })}
        onStockCard={() => setView({ kind: 'stockcard' })}
        onE3={() => setView({ kind: 'e3' })}
      />
      <footer className="footer">本工具仅供学习研究，不构成投资建议 · 数据来源：新浪/腾讯/东财/乐咕/百度</footer>
    </div>
  )
}

export default App

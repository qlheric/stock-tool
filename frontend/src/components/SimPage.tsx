import { useCallback, useEffect, useState } from 'react'
import { api, type SimData, type SimTrade } from '../api/client'
import { stripPrefix, useRealtimeQuotes } from '../hooks/useRealtimeQuotes'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

export default function SimPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [data, setData] = useState<SimData | null>(null)
  const [trades, setTrades] = useState<SimTrade[]>([])
  const [openCode, setOpenCode] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [p, t] = await Promise.all([api.simPositions(), api.simTrades(20)])
      setData(p)
      setTrades(t)
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
    const t = setInterval(load, 20000)
    return () => clearInterval(t)
  }, [load])

  // 盘中 2s 实时滚动：持仓现价 + 浮盈/市值重算
  const openPos = data?.positions.filter((p) => p.status === 'open') ?? []
  const rt = useRealtimeQuotes(openPos.map((p) => p.symbol))
  // 实时覆盖后的持仓视图
  const livePositions = openPos.map((p) => {
    const live = rt[stripPrefix(p.symbol)]
    if (!live || live.close == null || p.buy_price == null || p.buy_price <= 0) return p
    const current = live.close
    const float_pnl_pct = ((current - p.buy_price) / p.buy_price) * 100
    return { ...p, current, float_pnl_pct }
  })
  // 实时重算组合摘要（市值/浮盈跟随现价）
  const liveSummary = (() => {
    if (!data?.summary) return null
    const mv = livePositions.reduce((acc, p) => acc + (p.current ?? 0) * p.qty, 0)
    const cost = livePositions.reduce((acc, p) => acc + p.buy_price * p.qty, 0)
    const pnl = mv - cost
    return {
      ...data.summary,
      total_mv: mv,
      total_cost: cost,
      total_pnl: pnl,
      total_pnl_pct: cost > 0 ? (pnl / cost) * 100 : 0,
    }
  })()

  const open = async () => {
    setError('')
    if (!openCode.trim()) return
    try {
      await api.simOpen(openCode.trim())
      setOpenCode('')
      load()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const close = async (id: number) => {
    try {
      await api.simClose(id)
      load()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const checkStop = async () => {
    const r = await api.simCheckStop()
    setError(`止损检查完成：${r.closed} 笔触发平仓`)
    load()
  }

  const s = liveSummary ?? data?.summary

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">模拟盘</span>
          <span className="stock-code">每笔100股 · 默认止损8%</span>
        </div>
        <div style={{ marginLeft: 'auto' }}>
          <button className="run-btn" style={{ padding: '8px 16px', fontSize: 12 }} onClick={checkStop}>检查止损</button>
        </div>
      </header>

      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 组合摘要 */}
      {s && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <h3 className="panel-title">组合概览</h3>
          <div className="bt-stats">
            <div className="bt-stat">
              <span className="bt-label">持仓 / 已平</span>
              <span className="bt-value">{s.position_count} / {s.closed_count}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">总市值</span>
              <span className="bt-value">{fmt(s.total_mv)}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">总成本</span>
              <span className="bt-value">{fmt(s.total_cost)}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">浮动盈亏</span>
              <span className={`bt-value ${cls(s.total_pnl)}`}>
                {s.total_pnl >= 0 ? '+' : ''}{fmt(s.total_pnl)} ({s.total_pnl_pct >= 0 ? '+' : ''}{fmt(s.total_pnl_pct)}%)
              </span>
            </div>
          </div>
        </div>
      )}

      {/* 开仓 */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="add-row">
          <input
            value={openCode}
            onChange={(e) => setOpenCode(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && open()}
            placeholder="输入6位代码模拟买入，如 000858"
            className="add-input"
          />
          <button className="run-btn" style={{ padding: '9px 20px', fontSize: 13 }} onClick={open}>模拟买入</button>
        </div>
      </div>

      {/* 持仓 */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <h3 className="panel-title">持仓（{livePositions.length}）</h3>
        <div className="screener-table">
          <div className="srow thead">
            <span>名称</span>
            <span>买入价</span>
            <span>现价</span>
            <span>浮盈</span>
            <span>止损</span>
            <span>操作</span>
          </div>
          {livePositions.map((p) => (
            <div className="srow" key={p.id}>
              <span className="sname" style={{ cursor: 'pointer' }} onClick={() => onPick(p.symbol)}>
                {p.name} <span className="muted">{p.buy_date}</span>
              </span>
              <span>{fmt(p.buy_price)}</span>
              <span>{fmt(p.current)}</span>
              <span className={cls(p.float_pnl_pct)}>
                {p.float_pnl_pct && p.float_pnl_pct > 0 ? '+' : ''}
                {fmt(p.float_pnl_pct)}%
              </span>
              <span className="muted">{fmt(p.stop_price)}</span>
              <span>
                <button className="mini-btn" onClick={() => close(p.id)}>平仓</button>
              </span>
            </div>
          ))}
          {livePositions.length === 0 && (
            <p className="muted" style={{ padding: 12 }}>暂无持仓</p>
          )}
        </div>
      </div>

      {/* 已平仓 */}
      {data && data.positions.filter((p) => p.status === 'closed').length > 0 && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <h3 className="panel-title">已平仓</h3>
          <div className="screener-table">
            <div className="srow thead">
              <span>名称</span>
              <span>买入→卖出</span>
              <span>收益</span>
              <span>原因</span>
            </div>
            {data.positions.filter((p) => p.status === 'closed').map((p) => (
              <div className="srow" key={p.id}>
                <span className="sname">{p.name}</span>
                <span className="muted">{fmt(p.buy_price)} → {fmt(p.sell_price)}</span>
                <span className={cls(p.pnl_pct)}>
                  {p.pnl_pct && p.pnl_pct > 0 ? '+' : ''}{fmt(p.pnl_pct)}%
                </span>
                <span className="muted">{p.sell_date}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 交易流水 */}
      <div className="panel">
        <h3 className="panel-title">交易流水</h3>
        <div className="screener-table">
          {trades.map((t) => (
            <div className="srow" key={t.id}>
              <span className="muted">{t.trade_date}</span>
              <span className="sname">{t.name}</span>
              <span className={t.action === 'buy' ? 'up' : 'down'}>{t.action === 'buy' ? '买入' : '卖出'}</span>
              <span>{fmt(t.price)}</span>
              <span className="muted">{t.reason}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

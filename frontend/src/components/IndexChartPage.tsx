import { useEffect, useState } from 'react'
import { api, type IndexKlineResult } from '../api/client'
import { INDEX_PREFIX, useRealtimeQuotes } from '../hooks/useRealtimeQuotes'
import KlineChart from './KlineChart'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

const PERIODS = [
  { key: 'daily', label: '日K' },
  { key: 'weekly', label: '周K' },
  { key: 'monthly', label: '月K' },
] as const

export default function IndexChartPage({ code, onBack }: { code: string; onBack: () => void }) {
  const [data, setData] = useState<IndexKlineResult | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [period, setPeriod] = useState<'daily' | 'weekly' | 'monthly'>('daily')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    api
      .indexKline(code, 250, period)
      .then((r) => !cancelled && setData(r))
      .catch((e: unknown) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [code, period])

  // 盘中 2s 实时滚动：指数点位跳动（6 位代码歧义 → INDEX_PREFIX 补前缀）
  const rtKey = INDEX_PREFIX[code] ?? code
  const rt = useRealtimeQuotes([rtKey])

  if (loading) {
    return (
      <div className="page loading">
        <div className="loader" />
        <p>加载指数数据…</p>
      </div>
    )
  }

  if (!data || error) {
    return (
      <div className="page">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="error-banner">⚠ {error || '指数数据加载失败'}</div>
      </div>
    )
  }

  const last = data.klines[data.klines.length - 1]

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">{data.info.name}</span>
          <span className="stock-code">{data.info.code} · 指数K线</span>
        </div>
        {last && (() => {
          const livePct = rt[code]?.pct_chg ?? last.pct_chg
          const liveClose = rt[code]?.close ?? last.close
          return (
            <div style={{ marginLeft: 'auto', textAlign: 'right' }}>
              <div className="ind-price" style={{ fontSize: 22 }}>
                {fmt(liveClose)}
              </div>
              <div className={`ind-pct ${livePct != null && livePct >= 0 ? 'up' : 'down'}`}>
                {livePct != null && livePct > 0 ? '+' : ''}
                {fmt(livePct)}% · {rt[code] ? '实时' : last.trade_date}
              </div>
            </div>
          )
        })()}
      </header>

      <div className="panel chart-panel">
        <div className="period-tabs">
          {PERIODS.map((p) => (
            <button
              key={p.key}
              className={`chart-tab ${period === p.key ? 'active' : ''}`}
              onClick={() => setPeriod(p.key)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <KlineChart klines={data.klines} indicators={data.indicators ?? []} />
      </div>

      <div className="panel">
        <h3 className="panel-title">最近指数点位</h3>
        <div className="screener-table">
          <div className="srow thead">
            <span>日期</span>
            <span>开盘</span>
            <span>最高</span>
            <span>最低</span>
            <span>收盘</span>
            <span>涨跌</span>
          </div>
          {data.klines.slice(-15).reverse().map((k, i) => (
            <div className="srow" key={i}>
              <span className="muted">{k.trade_date}</span>
              <span>{k.open}</span>
              <span className="up">{k.high}</span>
              <span className="down">{k.low}</span>
              <span className="sname">{k.close}</span>
              <span className={k.pct_chg && k.pct_chg >= 0 ? 'up' : 'down'}>
                {k.pct_chg && k.pct_chg > 0 ? '+' : ''}
                {k.pct_chg ?? 0}%
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

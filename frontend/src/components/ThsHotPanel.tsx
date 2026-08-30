import { useCallback, useEffect, useState } from 'react'
import { api, type ThsHotData } from '../api/client'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

/** 同花顺人工标签热点：当日强势股 · 题材归因。后端接口未就绪时静默降级为"暂无数据"。 */
export default function ThsHotPanel() {
  const [data, setData] = useState<ThsHotData | null>(null)

  const load = useCallback(async () => {
    try {
      setData(await api.marketThsHot())
    } catch {
      setData(null) // 静默失败，界面显示"暂无数据"
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const items = data?.items ?? []

  return (
    <div className="panel">
      <div className="panel-title-row">
        <h3 className="panel-title">当日强势股 · 题材归因（同花顺人工标签）</h3>
        {data?.trade_date && <span className="muted" style={{ fontSize: 12 }}>{data.trade_date}</span>}
      </div>
      <div className="screener-table">
        <div className="srow thead" style={{ gridTemplateColumns: '110px 60px 70px 1fr' }}>
          <span>名称</span>
          <span>涨幅</span>
          <span>换手</span>
          <span>题材归因</span>
        </div>
        {items.map((it) => (
          <div className="srow" key={it.symbol} style={{ gridTemplateColumns: '110px 60px 70px 1fr' }}>
            <span className="sname">
              {it.name}
              <span className="muted" style={{ fontSize: 10 }}> {it.symbol}</span>
            </span>
            <span className={cls(it.pct)}>{it.pct != null && it.pct > 0 ? '+' : ''}{fmt(it.pct)}%</span>
            <span className="muted">{it.turnover != null ? `${fmt(it.turnover)}%` : '--'}</span>
            <span className="muted" style={{ fontSize: 11, whiteSpace: 'normal' }} title={it.reason}>{it.reason}</span>
          </div>
        ))}
        {items.length === 0 && <p className="muted" style={{ padding: 8 }}>暂无数据</p>}
      </div>
    </div>
  )
}

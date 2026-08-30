import { useCallback, useEffect, useState } from 'react'
import { api, type WatchItem } from '../api/client'
import { useRealtimeQuotes } from '../hooks/useRealtimeQuotes'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

export default function WatchPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [items, setItems] = useState<WatchItem[]>([])
  const [addCode, setAddCode] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setItems(await api.watchlist())
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
    const t = setInterval(load, 15000)
    return () => clearInterval(t)
  }, [load])

  // 盘中 2s 实时滚动：自选价格跳动
  const rt = useRealtimeQuotes(items.map((w) => w.symbol))

  const add = async () => {
    setError('')
    if (!addCode.trim()) return
    try {
      await api.addWatch(addCode.trim())
      setAddCode('')
      load()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const remove = async (id: number) => {
    await api.removeWatch(id)
    load()
  }

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">自选盯盘</span>
          <span className="stock-code">{items.length} 只 · 盘中2秒滚动</span>
        </div>
      </header>

      {error && <div className="error-banner">⚠ {error}</div>}

      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="add-row">
          <input
            value={addCode}
            onChange={(e) => setAddCode(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && add()}
            placeholder="输入6位代码添加自选，如 600519"
            className="add-input"
          />
          <button className="run-btn" style={{ padding: '9px 20px', fontSize: 13 }} onClick={add}>添加</button>
        </div>
      </div>

      <div className="panel">
        <div className="screener-table">
          <div className="srow thead">
            <span>代码</span>
            <span>名称</span>
            <span>收盘</span>
            <span>涨跌</span>
            <span>分组</span>
            <span>操作</span>
          </div>
          {items.length === 0 && <p className="muted" style={{ padding: 12 }}>暂无自选股，输入代码添加</p>}
          {items.map((w) => {
            const live = rt[w.symbol]
            const close = live?.close ?? w.close
            const pct = live?.pct_chg ?? w.pct_chg
            return (
              <div className="srow" key={w.id}>
                <span className="muted" style={{ cursor: 'pointer' }} onClick={() => onPick(w.symbol)}>{w.symbol}</span>
                <span className="sname" style={{ cursor: 'pointer' }} onClick={() => onPick(w.symbol)}>{w.name}</span>
                <span className={cls(pct)}>{fmt(close)}</span>
                <span className={cls(pct)}>
                  {pct && pct > 0 ? '+' : ''}
                  {fmt(pct)}%
                </span>
                <span className="muted">{w.group_name}</span>
                <span>
                  <button className="mini-btn danger" onClick={() => remove(w.id)}>移除</button>
                </span>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

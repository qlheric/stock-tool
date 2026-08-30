import { useEffect, useState } from 'react'
import { api, type SignalCard } from '../api/client'

const DIR_LABEL: Record<string, string> = { buy: '买入', sell: '卖出', hold: '观望' }

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

export default function SignalCardPanel({ code }: { code: string }) {
  const [card, setCard] = useState<SignalCard | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    api
      .signal(code)
      .then((d) => !cancelled && setCard(d))
      .catch((e: unknown) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
    return () => {
      cancelled = true
    }
  }, [code])

  if (error) return <div className="panel"><div className="error-banner">⚠ 信号加载失败：{error}</div></div>
  if (!card) return <div className="panel"><p className="muted">信号计算中…</p></div>

  const s = card.signal
  const l = card.levels
  const dirCls = s.direction === 'buy' ? 'up' : s.direction === 'sell' ? 'down' : 'flat'
  const res = card.trend?.resonance

  return (
    <div className="panel signal-card">
      <div className="signal-head">
        <div className={`signal-dir ${dirCls}`}>{DIR_LABEL[s.direction]}</div>
        <div className="signal-score-wrap">
          <span className={`signal-score ${dirCls}`}>{s.score > 0 ? '+' : ''}{s.score}</span>
          <span className="signal-confidence">置信度 {s.confidence}</span>
        </div>
        <div className="signal-meta muted">
          {card.trade_date} · 市场乘数 ×{s.multiplier}
          {res && <> · {res.label}</>}
        </div>
      </div>

      {/* 五维明细 */}
      <div className="dims-grid">
        {s.dims.map((d) => (
          <div className={`dim-cell ${d.score > 0 ? 'up' : d.score < 0 ? 'down' : 'flat'}`} key={d.dim}>
            <div className="dim-head">
              <span className="dim-label">{d.label}</span>
              <span className="dim-score">{d.score > 0 ? '+' : ''}{d.score}</span>
            </div>
            <div className="dim-signals">
              {d.signals.length === 0 && <span className="muted">—</span>}
              {d.signals.slice(0, 3).map((sg, i) => (
                <div className="dim-signal" key={i}>
                  <span className="dim-signal-name">{sg.name}</span>
                  <span className={`dim-signal-pts ${sg.points > 0 ? 'up' : sg.points < 0 ? 'down' : 'flat'}`}>
                    {sg.points > 0 ? '+' : ''}{sg.points}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {/* 参考价位 */}
      <div className="levels-row">
        <div className="level-item">
          <span className="level-label">参考买入</span>
          <span className="level-val">{l.entry.length === 2 ? `${fmt(l.entry[0])} ~ ${fmt(l.entry[1])}` : '--'}</span>
        </div>
        <div className="level-item">
          <span className="level-label">止损位</span>
          <span className="level-val down">{fmt(l.stop)}</span>
        </div>
        <div className="level-item">
          <span className="level-label">目标位</span>
          <span className="level-val up">{l.targets.length ? l.targets.map((t) => fmt(t)).join(' / ') : '--'}</span>
        </div>
        <div className="level-item">
          <span className="level-label">盈亏比</span>
          <span className="level-val">{l.ratio ? fmt(l.ratio) : '--'}</span>
        </div>
      </div>

      <div className="invalidate muted">⚠ 失效条件：{card.invalidate}</div>
    </div>
  )
}

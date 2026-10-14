import { useEffect, useState } from 'react'
import { api } from '../api/client'

/** 影子策略（CH-3 中证1000 指增）展示页 —— 独立于 18 策略进化链，只读观察。 */
export default function ShadowPage({ onBack }: { onBack: () => void }) {
  const [nav, setNav] = useState<Awaited<ReturnType<typeof api.shadowNav>>>([])
  const [holdings, setHoldings] = useState<Awaited<ReturnType<typeof api.shadowHoldings>> | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    api.shadowNav().then(setNav).catch((e) => setErr(String(e?.message || e)))
    api.shadowHoldings().then(setHoldings).catch(() => undefined)
  }, [])

  const last = nav[nav.length - 1]

  return (
    <div className="page">
      <button className="back-btn" onClick={onBack}>← 大盘</button>
      <h2 className="panel-title" style={{ marginTop: 10 }}>影子策略 · CH-3 中证1000 指增（观察期）</h2>

      {err && <div className="muted" style={{ color: 'var(--e3-fail)' }}>{err}</div>}

      {last && (
        <div className="panel" style={{ marginTop: 10, padding: 12 }}>
          <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap' }}>
            <div>
              <div className="muted">最新交易日</div>
              <div className="bt-value">{last.trade_date}</div>
            </div>
            <div>
              <div className="muted">策略累计净值</div>
              <div className="bt-value">{last.strategy_nav.toFixed(4)}</div>
            </div>
            <div>
              <div className="muted">基准累计净值</div>
              <div className="bt-value">{last.benchmark_nav.toFixed(4)}</div>
            </div>
            <div>
              <div className="muted">累计超额</div>
              <div className="bt-value" style={{ color: last.excess_nav >= 1 ? 'var(--ok)' : 'var(--e3-fail)' }}>
                {(last.excess_nav - 1) * 100 >= 0 ? '+' : ''}{((last.excess_nav - 1) * 100).toFixed(3)}%
              </div>
            </div>
          </div>
        </div>
      )}

      {holdings && (
        <div className="panel" style={{ marginTop: 10, padding: 12 }}>
          <div className="muted" style={{ marginBottom: 6 }}>
            最新调仓日 {holdings.trade_date ?? '—'} · 持仓 {holdings.count} 只 · 权重和 {holdings.weight_sum}
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {holdings.top.map((h) => (
              <span key={h.ts_code} className="chip" style={{ fontFamily: 'monospace' }}>
                {h.ts_code.replace(/\.(SH|SZ)$/, '')} {(h.weight * 100).toFixed(2)}%
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="panel" style={{ marginTop: 10, padding: 12 }}>
        <div className="muted" style={{ marginBottom: 6 }}>净值明细（策略 / 基准 / 超额 · 累计从 1.0 起）</div>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
          <thead>
            <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--line)' }}>
              <th style={{ padding: 4 }}>日期</th>
              <th style={{ padding: 4, textAlign: 'right' }}>策略当日</th>
              <th style={{ padding: 4, textAlign: 'right' }}>基准当日</th>
              <th style={{ padding: 4, textAlign: 'right' }}>超额</th>
              <th style={{ padding: 4, textAlign: 'right' }}>策略净值</th>
              <th style={{ padding: 4, textAlign: 'right' }}>超额净值</th>
            </tr>
          </thead>
          <tbody>
            {[...nav].reverse().map((r) => (
              <tr key={r.trade_date} style={{ borderBottom: '1px solid var(--line)' }}>
                <td style={{ padding: 4 }}>{r.trade_date}</td>
                <td style={{ padding: 4, textAlign: 'right', color: r.strategy_ret >= 0 ? 'var(--ok)' : 'var(--e3-fail)' }}>
                  {r.strategy_ret >= 0 ? '+' : ''}{r.strategy_ret.toFixed(3)}%
                </td>
                <td style={{ padding: 4, textAlign: 'right' }}>
                  {r.benchmark_ret >= 0 ? '+' : ''}{r.benchmark_ret.toFixed(3)}%
                </td>
                <td style={{ padding: 4, textAlign: 'right', color: r.excess_ret >= 0 ? 'var(--ok)' : 'var(--e3-fail)' }}>
                  {r.excess_ret >= 0 ? '+' : ''}{r.excess_ret.toFixed(3)}%
                </td>
                <td style={{ padding: 4, textAlign: 'right' }}>{r.strategy_nav.toFixed(4)}</td>
                <td style={{ padding: 4, textAlign: 'right' }}>{r.excess_nav.toFixed(4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="muted" style={{ marginTop: 10, fontSize: 12 }}>
        口径：三因子（反转/换手率/小市值）· 剔除最小 30% 壳 + 市值 20%~50% 段 · softmax 平滑权重 · 60 日调仓 · 收益 Π(1+pct_chg)。
        回测基准：夏普 2.75、回撤 0、后段外样本 +2.35（供对照，非实盘承诺）。
      </div>
    </div>
  )
}

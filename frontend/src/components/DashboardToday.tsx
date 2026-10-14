import { useEffect, useState } from 'react'
import { api } from '../api/client'

/** 预告类型 → 颜色（利好绿 / 利空红 / 中性黄）。 */
const TYPE_COLOR: Record<string, string> = {
  预增: 'var(--ok)', 扭亏: 'var(--ok)', 略增: 'var(--ok)', 续盈: 'var(--ok)',
  续亏: 'var(--e3-fail)', 略减: 'var(--e3-fail)', 预减: 'var(--e3-fail)', 首亏: 'var(--e3-fail)', 增亏: 'var(--e3-fail)',
  减亏: 'var(--warn)', 不确定: 'var(--warn)',
}

/** 当天决策台（第四步前端重构）：当天选股 + 预告方向 + 新闻发酵 —— 当天做决策的依据。 */
export default function DashboardToday({ onBack }: { onBack: () => void }) {
  const [today, setToday] = useState<Awaited<ReturnType<typeof api.dashboardToday>> | null>(null)
  const [fc, setFc] = useState<Awaited<ReturnType<typeof api.forecastDirection>> | null>(null)
  const [mj, setMj] = useState<Awaited<ReturnType<typeof api.modelJudgment>>>([])
  const [err, setErr] = useState('')

  useEffect(() => {
    api.dashboardToday(7).then(setToday).catch((e) => setErr(String(e?.message || e)))
    api.forecastDirection(7).then(setFc).catch(() => undefined)
    api.modelJudgment().then(setMj).catch(() => undefined)
  }, [])

  return (
    <div className="page">
      <button className="back-btn" onClick={onBack}>← 大盘</button>
      <h2 className="panel-title" style={{ marginTop: 10 }}>当天决策台</h2>

      {err && <div className="muted" style={{ color: 'var(--e3-fail)' }}>{err}</div>}

      {/* ⓪ 模型判断（第五步：高等模型每天实时判断） */}
      {mj.length > 0 && (
        <div className="panel" style={{ marginTop: 10, padding: 12, borderLeft: '3px solid var(--warn)' }}>
          <div className="muted" style={{ marginBottom: 6 }}>
            🧠 模型判断（{mj[0].judge_date} · 双模型交叉 · 参考信号非交易指令）
          </div>
          {mj.map((m) => (
            <div key={m.model} style={{ marginBottom: 10 }}>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 3 }}>
                {m.model === 'claude' ? 'Claude' : 'GPT'}：
              </div>
              {m.target && <div style={{ fontSize: 13, marginBottom: 3 }}><b>选股目标</b>：{m.target}</div>}
              {m.logic && <div style={{ fontSize: 12, marginBottom: 3 }}><b>逻辑</b>：{m.logic}</div>}
              {m.risk && <div style={{ fontSize: 12, color: 'var(--e3-fail)' }}><b>风险</b>：{m.risk}</div>}
            </div>
          ))}
        </div>
      )}

      {/* ① 当天选股 */}
      {today && (
        <div className="panel" style={{ marginTop: 10, padding: 12 }}>
          <div className="muted" style={{ marginBottom: 6 }}>当天选股（今天系统选出什么）</div>
          <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap' }}>
            <div>
              <div className="muted">早盘宝</div>
              <div className="bt-value">{today.picks.morning.count} 只</div>
              <div className="muted" style={{ fontSize: 11 }}>{today.picks.morning.trade_date ?? '—'}</div>
            </div>
            <div>
              <div className="muted">盘尾宝</div>
              <div className="bt-value">{today.picks.tail.count} 只</div>
              <div className="muted" style={{ fontSize: 11 }}>{today.picks.tail.trade_date ?? '—'}</div>
            </div>
            <div>
              <div className="muted">影子策略（CH-3 指增）</div>
              <div className="bt-value">{today.picks.shadow.count} 只</div>
              <div className="muted" style={{ fontSize: 11 }}>{today.picks.shadow.trade_date ?? '—'}</div>
            </div>
          </div>
        </div>
      )}

      {/* ② 预告方向 */}
      {fc && (
        <div className="panel" style={{ marginTop: 10, padding: 12 }}>
          <div className="muted" style={{ marginBottom: 6 }}>
            业绩预告方向（近 {fc.days} 天 · 共 {fc.count} 条）
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
            {Object.entries(fc.distribution).map(([t, c]) => (
              <span key={t} className="chip" style={{ color: TYPE_COLOR[t] ?? 'inherit' }}>
                {t} {c}
              </span>
            ))}
          </div>
          {fc.detail.length > 0 && (
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
              <thead>
                <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--line)' }}>
                  <th style={{ padding: 4 }}>股票</th>
                  <th style={{ padding: 4 }}>类型</th>
                  <th style={{ padding: 4, textAlign: 'right' }}>净利变动</th>
                  <th style={{ padding: 4, textAlign: 'right' }}>预告净利(万元)</th>
                </tr>
              </thead>
              <tbody>
                {fc.detail.slice(0, 15).map((r) => (
                  <tr key={`${r.ts_code}-${r.end_date}`} style={{ borderBottom: '1px solid var(--line)' }}>
                    <td style={{ padding: 4, fontFamily: 'monospace' }}>{r.ts_code.replace(/\.(SH|SZ|BJ)$/, '')}</td>
                    <td style={{ padding: 4, color: TYPE_COLOR[r.type] ?? 'inherit' }}>{r.type}</td>
                    <td style={{ padding: 4, textAlign: 'right', color: (r.p_change_max ?? 0) >= 0 ? 'var(--ok)' : 'var(--e3-fail)' }}>
                      {r.p_change_min ?? '—'}~{r.p_change_max ?? '—'}%
                    </td>
                    <td style={{ padding: 4, textAlign: 'right' }}>
                      {r.net_profit_min ?? '—'}~{r.net_profit_max ?? '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {/* ③ 新闻发酵 */}
      {today && today.news.length > 0 && (
        <div className="panel" style={{ marginTop: 10, padding: 12 }}>
          <div className="muted" style={{ marginBottom: 6 }}>当天新闻发酵</div>
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, lineHeight: 1.7 }}>
            {today.news.map((n, i) => (
              <li key={i}>
                {n.title}
                <span className="muted" style={{ marginLeft: 6, fontSize: 11 }}>{n.publish_time.slice(11, 16)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

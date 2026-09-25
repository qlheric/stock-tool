import { useEffect, useState } from 'react'
import { api, type UltimateStrategy } from '../api/client'

/**
 * 终极策略页（混合动态策略四层）—— 2026-09-22 立。
 *
 * 四层（老大 2026-09-22 认可「一天一个决策的作战指挥台」）：
 *   ① 决策层：环境四态 + 出手/空仓 + 仓位档
 *   ② 组合层：今日选股按策略分组 + 权重
 *   ③ 执行层：精选 top 5（人力可操作）+ 止损/封板
 *   ④ 验证层：3 年回测净值曲线 + 绩效
 *
 * Web 前端定位：研究/复盘（多、详、可下钻）；大屏定位：盯盘/决策（少、快、一屏）。
 */

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function pct(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return `${v > 0 ? '+' : ''}${(v * 100).toFixed(digits)}%`
}

/** 极简净值曲线（SVG，无第三方图表库） */
function EquityCurve({ curve }: { curve: number[] }) {
  if (!curve || curve.length < 2) return <div className="empty-inline">净值曲线待生成</div>
  const w = 560
  const h = 140
  const min = Math.min(...curve)
  const max = Math.max(...curve)
  const span = max - min || 1
  const pts = curve.map((v, i) => {
    const x = (i / (curve.length - 1)) * w
    const y = h - ((v - min) / span) * h
    return `${x.toFixed(1)},${y.toFixed(1)}`
  })
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" height={h} style={{ display: 'block' }}>
      <polyline points={pts.join(' ')} fill="none" stroke="#8FD3E8" strokeWidth="1.5" />
    </svg>
  )
}

export default function UltimateStrategyPage({
  onBack,
  onPick,
}: {
  onBack: () => void
  onPick: (code: string) => void
}) {
  const [data, setData] = useState<UltimateStrategy | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    api
      .ultimateStrategy()
      .then((d) => {
        if (!cancelled) setData(d)
      })
      .catch((e: unknown) => {
        if (!cancelled) {
          const msg = e instanceof Error ? e.message : String(e)
          // P2-B（1610 单）：API 成功但 data=null 时，client 抛的 msg 是「ok」
          // 不是错误文案 —— 兜底为「返回结构异常」，不许显示 ok
          setError(msg.trim() === 'ok' ? '返回结构异常（服务端 data 为空）' : msg)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (error) {
    return (
      <div className="page">
        <div className="page-head">
          <button className="btn" onClick={onBack}>
            ← 返回
          </button>
          <h2>终极策略</h2>
        </div>
        <div className="error">{error}</div>
      </div>
    )
  }
  if (!data) return <div className="page">加载中…</div>

  // —— P2-A（1610 单）：把「真·无候选」与「壳异常」区分开 ——
  // 壳异常：data 非 null 但结构缺层/缺字段/类型错 ⇒ 数据管线坏了，不是「今日没票」
  const missing: string[] = []
  if (!data.decision || typeof data.decision !== 'object') missing.push('decision（决策层）')
  else {
    if (typeof data.decision.env !== 'string' && data.decision.env !== null) missing.push('decision.env')
    if (typeof data.decision.action !== 'string') missing.push('decision.action')
    if (typeof data.decision.date !== 'string') missing.push('decision.date')
  }
  if (!data.portfolio || typeof data.portfolio !== 'object') missing.push('portfolio（组合层）')
  else {
    if (!Array.isArray(data.portfolio.strategies)) missing.push('portfolio.strategies')
    if (typeof data.portfolio.total_picks !== 'number') missing.push('portfolio.total_picks')
  }
  if (!data.execution || typeof data.execution !== 'object') missing.push('execution（执行层）')
  else {
    if (!Array.isArray(data.execution.picks)) missing.push('execution.picks')
    if (typeof data.execution.candidate_count !== 'number') missing.push('execution.candidate_count')
  }
  // 1840 单：三态字段缺失 ⇒ 属「壳异常」（旧后端），不许退化成「今日无候选」
  if (!data.selection_state || typeof data.selection_state !== 'object') {
    missing.push('selection_state（选股层三态）')
  } else if (typeof data.selection_state.state !== 'string') {
    missing.push('selection_state.state')
  }
  if (missing.length > 0) {
    return (
      <div className="page">
        <div className="page-head">
          <button className="btn" onClick={onBack}>
            ← 返回
          </button>
          <h2>终极策略</h2>
        </div>
        <div className="error">
          ⚠ 数据异常：接口返回结构缺失（{missing.join('、')}）——数据管线可能异常，非「今日无候选」
        </div>
      </div>
    )
  }

  // —— P1（1840 单）：选股层三态显式化 ——
  // 判据**落在后端**（`data.selection_state`），前端只呈现；**禁用「数组长度为 0」当唯一信号**
  // （那正是「选股层零行」与「真无候选」同形的来源）。②③ 文案必须明显不同（§二.2 禁令）。
  const sel = data.selection_state

  if (sel.state === 'failed') {
    // ③ 未跑 / 失败 = 告警态：必须带失败原因与采集刻
    return (
      <div className="page">
        <div className="page-head">
          <button className="btn" onClick={onBack}>
            ← 返回
          </button>
          <h2>终极策略 · 混合动态</h2>
          <span className="muted">{sel.as_of ?? data.decision.date}</span>
        </div>
        <div className="error">
          ⚠ 选股层未产出：{sel.reason}
        </div>
        <div className="card">
          <h3>这不是「今日无候选」</h3>
          <div className="muted">
            选股层状态 <b>未跑/失败</b> · 数据日期 {sel.as_of ?? '—'} · 判定刻 {sel.checked_at}
          </div>
          <div className="muted">
            机械复算：候选行数 {sel.evidence.candidate_count ?? '—'} · 当日进化轮次{' '}
            {sel.evidence.round_exists === true ? `存在（第 ${sel.evidence.round_no} 轮）` : '不存在'}
          </div>
        </div>
      </div>
    )
  }

  if (sel.state === 'empty') {
    // ② 跑完了但零候选 = 正常空态（文案**明说"已跑完"**，且与 ③ 明显不同）
    return (
      <div className="page">
        <div className="page-head">
          <button className="btn" onClick={onBack}>
            ← 返回
          </button>
          <h2>终极策略 · 混合动态</h2>
          <span className="muted">{sel.as_of ?? data.decision.date}</span>
        </div>
        <div className="card">
          <h3>已跑完，今日无合格候选</h3>
          <div className="muted">
            数据日期 {sel.as_of ?? '—'} · 选股层状态 <b>已跑完且零候选</b>（正常空态）· 判定刻 {sel.checked_at}
          </div>
          <div className="muted">
            机械复算：候选行数 0 · 当日进化轮次已建（第 {sel.evidence.round_no} 轮）
          </div>
          <div className="muted">
            环境 {data.decision.env ?? '未知'} · 操作 {data.decision.action} · 仓位 {data.decision.position_level}
          </div>
        </div>
      </div>
    )
  }

  const dec = data.decision
  const port = data.portfolio
  const exe = data.execution
  const val = data.validation

  return (
    <div className="page">
      <div className="page-head">
        <button className="btn" onClick={onBack}>
          ← 返回
        </button>
        <h2>终极策略 · 混合动态</h2>
        <span className="muted">{dec.date}</span>
      </div>

      {/* ① 决策层 */}
      <section className="card">
        <h3>① 决策层 · 今天动不动手</h3>
        <div style={{ display: 'flex', gap: 24, alignItems: 'baseline', flexWrap: 'wrap' }}>
          <div>
            <span className="muted">环境</span>{' '}
            <strong style={{ fontSize: 20 }}>{dec.env ?? '未知'}</strong>
          </div>
          <div>
            <span className="muted">操作</span>{' '}
            <strong style={{ fontSize: 20, color: dec.action === '空仓' ? '#FFB700' : '#4AFF00' }}>
              {dec.action}
            </strong>
          </div>
          <div>
            <span className="muted">仓位</span> <strong>{dec.position_level}</strong>
          </div>
          {dec.reason && <div className="muted">{dec.reason}</div>}
        </div>
      </section>

      {/* ② 组合层 */}
      <section className="card">
        <h3>② 组合层 · 混合了哪些策略</h3>
        <div className="muted">
          候选 {port.total_picks} 只 / {port.strategy_count} 个策略
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>策略</th>
              <th>选股数</th>
              <th>均分</th>
            </tr>
          </thead>
          <tbody>
            {port.strategies.map((s) => (
              <tr key={s.strategy_type}>
                <td>{s.strategy_type}</td>
                <td>{s.count}</td>
                <td>{fmt(s.avg_score)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {/* ③ 执行层 */}
      <section className="card">
        <h3>③ 执行层 · 人力可操作（精选 top {exe.top_n}）</h3>
        <div className="muted">
          从 {exe.candidate_count} 只候选精选 {exe.count} 只（有止损优先 + score 降序 + 去重）
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>代码</th>
              <th>名称</th>
              <th>策略</th>
              <th>入场</th>
              <th>止损</th>
              <th>风险%</th>
              <th>可买</th>
            </tr>
          </thead>
          <tbody>
            {exe.picks.map((p) => (
              <tr key={p.ts_code} onClick={() => onPick(p.ts_code)} style={{ cursor: 'pointer' }}>
                <td>{p.symbol}</td>
                <td>{p.name}</td>
                <td className="muted">{p.strategy_type}</td>
                <td>{fmt(p.entry_price)}</td>
                <td>{fmt(p.stop_price)}</td>
                <td>{fmt(p.risk_pct)}</td>
                <td>
                  {p.limit_ok === true ? '✅' : p.limit_ok === false ? '⚠ 涨停封板' : '--'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {/* ④ 验证层 */}
      <section className="card">
        <h3>④ 验证层 · 历史上这么干赚不赚</h3>
        {!val ? (
          <div className="muted">验证层待生成（运行 dsh_build_ultimate_validation.py）</div>
        ) : (
          <>
            <div className="muted">{val.note}</div>
            <table className="table">
              <thead>
                <tr>
                  <th>配置</th>
                  <th>累计</th>
                  <th>年化</th>
                  <th>最大回撤</th>
                  <th>夏普</th>
                </tr>
              </thead>
              <tbody>
                {val.configs.map((c) => (
                  <tr key={c.name}>
                    <td>{c.name}</td>
                    <td className={c.total && c.total > 0 ? 'up' : 'down'}>{pct(c.total)}</td>
                    <td>{pct(c.annual)}</td>
                    <td className="down">{pct(-Math.abs(c.mdd))}</td>
                    <td>{fmt(c.sharpe)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {val.configs.map((c) => (
              <div key={`curve-${c.name}`} style={{ marginTop: 12 }}>
                <div className="muted">{c.name} 净值曲线（{c.n_rebal} 期，闸门空仓 {c.n_gate} 期）</div>
                <EquityCurve curve={c.curve} />
              </div>
            ))}
          </>
        )}
      </section>
    </div>
  )
}

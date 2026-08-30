import { useCallback, useEffect, useState } from 'react'
import {
  api,
  type CapitalEntry,
  type ConcentrationData,
  type DrawdownData,
  type IntradayStatus,
  type PositionSignalData,
  type RiskDashboard,
  type TradePlan,
} from '../api/client'
import { stripPrefix, useRealtimeQuotes } from '../hooks/useRealtimeQuotes'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function money(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  const abs = Math.abs(v)
  const s = abs >= 10000 ? `${(abs / 10000).toFixed(2)}万` : abs.toFixed(0)
  return (v < 0 ? '-' : '') + s
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

/** 本地时区日期（YYYY-MM-DD，避免 toISOString 的 UTC 时差） */
function todayStr(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

const CAP_TYPES: Record<string, string> = { init: '年初资金', deposit: '入金', withdraw: '出金' }
const PLAN_STATUS: Record<string, string> = {
  planned: '计划中',
  executed: '已执行',
  closed: '已平仓',
  abandoned: '已放弃',
}

type Tab = 'dashboard' | 'drawdown' | 'plans' | 'concentration'

/* ---------------- ① 年度收益仪表盘 ---------------- */

function DashboardTab() {
  const [dash, setDash] = useState<RiskDashboard | null>(null)
  const [capital, setCapital] = useState<CapitalEntry[]>([])
  const [error, setError] = useState('')
  const [form, setForm] = useState({ entry_date: '', entry_type: 'init', amount: '', note: '' })

  const load = useCallback(async () => {
    try {
      setDash(await api.riskDashboard())
      setCapital(await api.riskCapital())
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
    // 盘中跟随实时：权益/浮动盈亏 15s 刷新（年度收益率随模拟盘现价波动）
    const t = setInterval(load, 15000)
    return () => clearInterval(t)
  }, [load])

  const add = async () => {
    setError('')
    if (!form.entry_date || !form.amount) return
    try {
      await api.riskAddCapital({
        entry_date: form.entry_date,
        entry_type: form.entry_type,
        amount: parseFloat(form.amount),
        note: form.note,
      })
      setForm({ entry_date: '', entry_type: 'init', amount: '', note: '' })
      load()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 资金设置 */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <h3 className="panel-title">资金账本（收益率基准）</h3>
        <div className="form-grid">
          <label>
            日期
            <input value={form.entry_date} onChange={(e) => setForm({ ...form, entry_date: e.target.value })} placeholder="YYYY-MM-DD" />
          </label>
          <label>
            类型
            <select value={form.entry_type} onChange={(e) => setForm({ ...form, entry_type: e.target.value })}>
              <option value="init">年初资金</option>
              <option value="deposit">入金</option>
              <option value="withdraw">出金</option>
            </select>
          </label>
          <label>
            金额（元）
            <input value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} placeholder="如 100000" type="number" />
          </label>
          <label>
            备注
            <input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="可选" />
          </label>
        </div>
        <button className="run-btn" style={{ padding: '8px 22px', fontSize: 13 }} onClick={add}>记一笔</button>
        {capital.length > 0 && (
          <div className="screener-table" style={{ marginTop: 12 }}>
            {capital.map((c) => (
              <div className="srow" key={c.id} style={{ gridTemplateColumns: '110px 80px 120px 1fr' }}>
                <span className="muted">{c.entry_date}</span>
                <span>{CAP_TYPES[c.entry_type] || c.entry_type}</span>
                <span className={c.entry_type === 'withdraw' ? 'down' : 'up'}>
                  {c.entry_type === 'withdraw' ? '-' : '+'}{fmt(c.amount, 0)}
                </span>
                <span className="muted">{c.note || '—'}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {dash && (
        <>
          {/* 收益总览 */}
          <div className="risk-grid">
            <div className="panel">
              <h3 className="panel-title">{dash.year} 年度收益率</h3>
              <div className="ind-main">
                <span className={`ind-price ${cls(dash.ytd_pct)}`}>
                  {dash.ytd_pct > 0 ? '+' : ''}{fmt(dash.ytd_pct)}%
                </span>
                <span className="muted">目标：80% 达标 · 60% 及格 · 不低于 50%</span>
              </div>
              <div className="bt-stats">
                <div className="bt-stat">
                  <span className="bt-label">当前权益</span>
                  <span className="bt-value">{money(dash.equity)}</span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">资金基准</span>
                  <span className="bt-value">{money(dash.capital)}</span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">已实现盈亏</span>
                  <span className={`bt-value ${cls(dash.realized_ytd)}`}>{money(dash.realized_ytd)}</span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">浮动盈亏</span>
                  <span className={`bt-value ${cls(dash.float_pnl)}`}>{money(dash.float_pnl)}</span>
                </div>
              </div>
              <p className="risk-note" style={{ marginBottom: 0 }}>
                年初资金 {money(dash.base_capital)} · 年内净出入金 {dash.flows_ytd > 0 ? '+' : ''}{money(dash.flows_ytd)} · 持仓 {dash.open_count} 只 · 年内已过 {dash.days_elapsed}/{dash.days_total} 天
              </p>
            </div>

            {/* 目标进度 */}
            <div className="panel">
              <h3 className="panel-title">年度目标进度</h3>
              {dash.goals.map((g) => (
                <div className="goal-row" key={g.target}>
                  <span className="goal-label">{g.target}% 目标</span>
                  <div className="goal-bar">
                    <div
                      className={`goal-fill ${g.reached ? 'reached' : ''}`}
                      style={{ width: `${Math.min(g.progress, 100)}%` }}
                    />
                  </div>
                  <span className="goal-num">
                    {g.reached ? '✓ 已达成' : `差 ${fmt(Math.max(g.gap, 0))}pt`}
                  </span>
                </div>
              ))}
              {/* 进度 vs 时间 + 剩余所需月均 */}
              {dash.path && (
                <div style={{ marginTop: 10 }}>
                  <div className="goal-row" style={{ borderBottom: 'none' }}>
                    <span className="goal-label">时间进度</span>
                    <div className="goal-bar">
                      <div className="goal-fill" style={{ width: `${Math.min(dash.path.progress_time_pct, 100)}%`, background: 'linear-gradient(90deg,#5b8def,#3f6fd8)', boxShadow: '0 0 10px rgba(95,140,240,.35)' }} />
                    </div>
                    <span className="goal-num">{fmt(dash.path.progress_time_pct, 0)}%</span>
                  </div>
                  {dash.path.targets.map((t) => (
                    <p key={t.target} className="risk-note" style={{ margin: '4px 0 0' }}>
                      {dash.ytd_pct >= t.target
                        ? `${t.target}% 目标已达成 ✓`
                        : `距 ${t.target}% 目标还差 ${fmt(t.gap)}pt · 剩余 ${dash.path?.days_remaining ?? '--'} 天，需月均 ${fmt(t.required_monthly)}%`}
                    </p>
                  ))}
                  {dash.path.targets[0] && dash.path.targets[0].required_monthly > 10 && (
                    <p className="strategy-monitor fail" style={{ marginTop: 8, marginBottom: 0 }}>
                      ⚠ 节奏偏慢：达标 80% 需要月均 {fmt(dash.path.targets[0].required_monthly)}%——优先控回撤（少亏）而非追高，等待赚钱效应回升再重仓。
                    </p>
                  )}
                </div>
              )}
              <p className="risk-note" style={{ marginTop: 10, marginBottom: 0 }}>
                少亏优先：亏钱轻仓空仓、赚钱重仓，达标靠控制回撤而非追高。
              </p>
            </div>
          </div>

          {/* 月度/周盈亏 */}
          <div className="risk-grid" style={{ marginTop: 16 }}>
            <div className="panel">
              <h3 className="panel-title">月度盈亏（已实现）</h3>
              {dash.monthly.length === 0 ? (
                <p className="muted">本年度暂无已平仓记录</p>
              ) : (
                <div className="screener-table">
                  <div className="srow thead" style={{ gridTemplateColumns: '1fr 120px' }}>
                    <span>月份</span>
                    <span>盈亏</span>
                  </div>
                  {dash.monthly.map((m) => (
                    <div className="srow" key={m.period} style={{ gridTemplateColumns: '1fr 120px' }}>
                      <span className="muted">{m.period}</span>
                      <span className={cls(m.pnl)}>{m.pnl > 0 ? '+' : ''}{money(m.pnl)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="panel">
              <h3 className="panel-title">周盈亏（已实现）</h3>
              {dash.weekly.length === 0 ? (
                <p className="muted">本年度暂无已平仓记录</p>
              ) : (
                <div className="screener-table">
                  <div className="srow thead" style={{ gridTemplateColumns: '1fr 120px' }}>
                    <span>周</span>
                    <span>盈亏</span>
                  </div>
                  {dash.weekly.slice(-12).reverse().map((w) => (
                    <div className="srow" key={w.period} style={{ gridTemplateColumns: '1fr 120px' }}>
                      <span className="muted">{w.period}</span>
                      <span className={cls(w.pnl)}>{w.pnl > 0 ? '+' : ''}{money(w.pnl)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </>
  )
}

/* ---------------- ② 回撤预警 ---------------- */

function DrawdownTab() {
  const [data, setData] = useState<DrawdownData | null>(null)
  const [intraday, setIntraday] = useState<IntradayStatus | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const [d, i] = await Promise.all([api.riskDrawdown(), api.riskIntradayStatus()])
      setData(d)
      setIntraday(i)
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const snapshot = async (intraday: boolean) => {
    setBusy(true)
    try {
      await api.riskSnapshot(intraday)
      load()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const l = data?.latest
  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}

      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-title-row">
          <h3 className="panel-title">回撤状态</h3>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="run-btn" style={{ padding: '6px 14px', fontSize: 12 }} onClick={() => snapshot(true)} disabled={busy}>
              {busy ? '检查中…' : '盘中熔断检查'}
            </button>
            <button className="run-btn" style={{ padding: '6px 14px', fontSize: 12 }} onClick={() => snapshot(false)} disabled={busy}>
              {busy ? '快照中…' : '日级快照'}
            </button>
          </div>
        </div>
        <div className="bt-stats">
          <div className="bt-stat">
            <span className="bt-label">最新权益</span>
            <span className="bt-value">{l ? money(l.equity) : '--'}</span>
          </div>
          <div className="bt-stat">
            <span className="bt-label">单日涨跌</span>
            <span className={`bt-value ${l ? cls(l.daily_pnl_pct) : ''}`}>
              {l && l.daily_pnl_pct > 0 ? '+' : ''}{l ? fmt(l.daily_pnl_pct) : '--'}%
            </span>
          </div>
          <div className="bt-stat">
            <span className="bt-label">峰值权益</span>
            <span className="bt-value">{l ? money(l.peak_equity) : '--'}</span>
          </div>
          <div className="bt-stat">
            <span className="bt-label">累计回撤</span>
            <span className={`bt-value ${l ? cls(l.drawdown_pct) : ''}`}>{l ? fmt(l.drawdown_pct) : '--'}%</span>
          </div>
        </div>
        <div style={{ marginTop: 12, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <span className={`strategy-monitor ${data?.status.daily_warn ? 'fail' : 'normal'}`}>
            单日亏损 &gt;{data?.thresholds.daily_loss}% → {data?.status.daily_warn ? '已触发，强制降仓' : '未触发'}
          </span>
          <span className={`strategy-monitor ${data?.status.drawdown_warn ? 'fail' : 'normal'}`}>
            累计回撤 &gt;{data?.thresholds.drawdown}% → {data?.status.drawdown_warn ? '已触发，降至≤30%或空仓' : '未触发'}
          </span>
          {intraday && (
            <span className={`strategy-monitor ${intraday.frozen ? 'fail' : 'normal'}`}>
              日内熔断 ≤-{fmt(intraday.threshold, 0)}% → 当前 {intraday.day_pct > 0 ? '+' : ''}{fmt(intraday.day_pct)}%
              {intraday.frozen ? ' · 已熔断，今日停止开新仓' : ' · 未熔断'}
            </span>
          )}
        </div>
        {intraday?.frozen && (
          <div className="error-banner" style={{ marginTop: 10, marginBottom: 0 }}>
            🛑 今日已触发日内熔断（{fmt(intraday.day_pct)}%）：停止开新仓，持仓按卖出信号处理，明日再战。
          </div>
        )}
        <p className="risk-note" style={{ marginBottom: 0 }}>
          每个交易日 15:50 自动日级快照；盘中每 3 分钟检查日内熔断（有持仓时）；触发阈值时写入「预警中心」站内记录。
        </p>
      </div>

      <div className="risk-grid">
        <div className="panel">
          <h3 className="panel-title">权益快照序列</h3>
          {!data || data.series.length === 0 ? (
            <p className="muted">暂无快照。点击「立即快照」生成第一条（需先设置资金账本）。</p>
          ) : (
            <div className="screener-table">
              <div className="srow thead" style={{ gridTemplateColumns: '1fr 110px 90px 90px' }}>
                <span>日期</span>
                <span>权益</span>
                <span>单日</span>
                <span>回撤</span>
              </div>
              {data.series.slice(-14).reverse().map((s) => (
                <div className="srow" key={s.trade_date} style={{ gridTemplateColumns: '1fr 110px 90px 90px' }}>
                  <span className="muted">{s.trade_date}</span>
                  <span>{money(s.equity)}</span>
                  <span className={cls(s.daily_pnl_pct)}>{s.daily_pnl_pct > 0 ? '+' : ''}{fmt(s.daily_pnl_pct)}%</span>
                  <span className={s.drawdown_pct < 0 ? 'down' : 'flat'}>{fmt(s.drawdown_pct)}%</span>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="panel">
          <h3 className="panel-title">风控预警记录</h3>
          {!data || data.alerts.length === 0 ? (
            <p className="muted">暂无风控预警（安全状态）</p>
          ) : (
            <div className="screener-table">
              {data.alerts.map((a) => (
                <div className="srow" key={a.id} style={{ gridTemplateColumns: '1fr', fontSize: 12 }}>
                  <span className="up">{a.content}</span>
                  <span className="muted" style={{ fontSize: 11 }}>{a.triggered_at}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </>
  )
}

/* ---------------- ③ 交易计划执行跟踪 ---------------- */

function PlanRow({ plan, onPick, onChanged }: { plan: TradePlan; onPick: (code: string) => void; onChanged: () => void }) {
  const [execOpen, setExecOpen] = useState(false)
  const [closeOpen, setCloseOpen] = useState(false)
  const [review, setReview] = useState<TradePlan | null>(null)
  const [showReview, setShowReview] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const [execForm, setExecForm] = useState({ date: todayStr(), price: '' })
  const [closeForm, setCloseForm] = useState({ date: todayStr(), price: '', reason: '止盈' })

  const doExec = async () => {
    if (!execForm.price) return
    setBusy(true)
    setErr('')
    try {
      await api.riskExecPlan(plan.id, execForm.date, parseFloat(execForm.price))
      setExecOpen(false)
      onChanged()
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const doClose = async () => {
    if (!closeForm.price) return
    setBusy(true)
    setErr('')
    try {
      await api.riskClosePlan(plan.id, closeForm.date, parseFloat(closeForm.price), closeForm.reason)
      setCloseOpen(false)
      onChanged()
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const doAbandon = async () => {
    setBusy(true)
    setErr('')
    try {
      await api.riskAbandonPlan(plan.id, '放弃执行')
      onChanged()
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const doDelete = async () => {
    if (!window.confirm(`删除 ${plan.name} 的交易计划？`)) return
    setErr('')
    try {
      await api.riskDeletePlan(plan.id)
      onChanged()
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e))
    }
  }

  const toggleReview = async () => {
    if (!showReview) {
      setErr('')
      try {
        setReview(await api.riskPlanReview(plan.id))
      } catch (e: unknown) {
        setErr(e instanceof Error ? e.message : String(e))
        return
      }
    }
    setShowReview((v) => !v)
  }

  const r = plan
  return (
    <div className="plan-card">
      <div className="plan-head">
        <span className="plan-stock" onClick={() => onPick(r.symbol)}>{r.name} <span className="muted" style={{ fontWeight: 400 }}>{r.symbol}</span></span>
        <span className={`plan-badge ${r.status}`}>{PLAN_STATUS[r.status] || r.status}</span>
        {r.result_pnl_pct != null && <span className={cls(r.result_pnl_pct)} style={{ fontWeight: 700 }}>{r.result_pnl_pct > 0 ? '+' : ''}{fmt(r.result_pnl_pct)}%</span>}
      </div>
      <div className="plan-meta">
        <span>计划日 <em>{r.plan_date}</em></span>
        <span>计划买入 <em>{fmt(r.entry_price)}</em></span>
        <span>止损 <em className="down">{fmt(r.stop_price)}</em></span>
        <span>止盈 <em className="up">{fmt(r.target_price)}</em></span>
        <span>仓位 <em>{fmt(r.position_pct, 0)}%</em></span>
        {r.exec_price != null && <span>实际买入 <em>{fmt(r.exec_price)}</em>（{r.exec_date}）</span>}
        {r.exit_price != null && <span>卖出 <em>{fmt(r.exit_price)}</em>（{r.exit_date} · {r.exit_reason || '—'}）</span>}
      </div>
      {r.odds && r.odds.risk_reward != null && (
        <div className={`plan-verdict ${r.odds.risk_reward >= 2 ? 'ok' : r.odds.risk_reward >= 1.5 ? 'warn' : 'fail'}`} style={{ marginTop: 0, marginBottom: 6 }}>
          <strong>赔率测算：</strong>盈亏比 {fmt(r.odds.risk_reward, 2)}R · 期望值 {r.odds.expectancy != null && r.odds.expectancy > 0 ? '+' : ''}{fmt(r.odds.expectancy, 2)}R（假设胜率 {Math.round(r.odds.win_rate * 100)}%） · <strong>{r.odds.verdict}</strong>
        </div>
      )}
      {r.buy_logic && <div className="plan-logic">买入逻辑：{r.buy_logic}</div>}

      <div className="plan-actions">
        {r.status === 'planned' && (
          <>
            <button className="mini-btn" onClick={() => setExecOpen((v) => !v)} disabled={busy}>标记买入</button>
            <button className="mini-btn" onClick={doAbandon} disabled={busy}>放弃</button>
          </>
        )}
        {r.status === 'executed' && (
          <button className="mini-btn" onClick={() => setCloseOpen((v) => !v)} disabled={busy}>标记卖出</button>
        )}
        {r.status === 'closed' && (
          <button className="mini-btn" onClick={toggleReview}>复盘对照</button>
        )}
        <button className="mini-btn danger" onClick={doDelete} disabled={busy}>删除</button>
      </div>

      {err && <div className="plan-verdict warn">⚠ {err}</div>}

      {execOpen && (
        <div className="plan-inline-form">
          <input value={execForm.date} onChange={(e) => setExecForm({ ...execForm, date: e.target.value })} />
          <input value={execForm.price} onChange={(e) => setExecForm({ ...execForm, price: e.target.value })} placeholder="实际买入价" type="number" />
          <button className="run-btn" style={{ padding: '6px 16px', fontSize: 12 }} onClick={doExec} disabled={busy}>确认</button>
        </div>
      )}
      {closeOpen && (
        <div className="plan-inline-form">
          <input value={closeForm.date} onChange={(e) => setCloseForm({ ...closeForm, date: e.target.value })} />
          <input value={closeForm.price} onChange={(e) => setCloseForm({ ...closeForm, price: e.target.value })} placeholder="卖出价" type="number" />
          <select value={closeForm.reason} onChange={(e) => setCloseForm({ ...closeForm, reason: e.target.value })}>
            <option value="止盈">止盈</option>
            <option value="止损">止损</option>
            <option value="破位">破位</option>
            <option value="主动">主动</option>
          </select>
          <button className="run-btn" style={{ padding: '6px 16px', fontSize: 12 }} onClick={doClose} disabled={busy}>确认</button>
        </div>
      )}
      {showReview && review && (
        <div className={`plan-verdict ${review.verdict && review.verdict.discipline === '守纪律' ? 'ok' : 'warn'}`}>
          {review.verdict ? (
            <>
              <strong>复盘：</strong>
              按计划买入 {review.verdict.exec_ok == null ? '—' : review.verdict.exec_ok ? '✓' : '✗（偏差>2%）'}
              {' · '}止损 {review.verdict.stop_hit ? '✓ 触发并执行' : '未触发'}
              {' · '}止盈 {review.verdict.target_hit ? '✓ 到达' : '未到'}
              {' · '}结果 {review.verdict.pnl_pct != null && review.verdict.pnl_pct > 0 ? '+' : ''}{fmt(review.verdict.pnl_pct)}%
              {' · '}<strong>{review.verdict.discipline}</strong>
            </>
          ) : (
            <>该计划尚未平仓，无复盘数据。</>
          )}
        </div>
      )}
    </div>
  )
}

function PlansTab({ onPick }: { onPick: (code: string) => void }) {
  const [plans, setPlans] = useState<TradePlan[]>([])
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [form, setForm] = useState({
    code: '', plan_date: todayStr(), buy_logic: '',
    entry_price: '', stop_price: '', target_price: '', position_pct: '',
  })

  const load = useCallback(async (s: string) => {
    try {
      setPlans(await api.riskPlans(s))
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load(status)
  }, [load, status])

  const create = async () => {
    setError('')
    if (!form.code.trim()) return
    try {
      await api.riskCreatePlan({
        code: form.code.trim(),
        plan_date: form.plan_date,
        buy_logic: form.buy_logic,
        entry_price: form.entry_price ? parseFloat(form.entry_price) : null,
        stop_price: form.stop_price ? parseFloat(form.stop_price) : null,
        target_price: form.target_price ? parseFloat(form.target_price) : null,
        position_pct: form.position_pct ? parseFloat(form.position_pct) : null,
      })
      setForm({ ...form, code: '', buy_logic: '', entry_price: '', stop_price: '', target_price: '', position_pct: '' })
      load(status)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}

      <div className="panel" style={{ marginBottom: 16 }}>
        <h3 className="panel-title">新建交易计划（买入前先写清：为什么买 / 止损 / 止盈 / 仓位）</h3>
        <div className="form-grid">
          <label>
            代码
            <input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} placeholder="600519" />
          </label>
          <label>
            计划日期
            <input value={form.plan_date} onChange={(e) => setForm({ ...form, plan_date: e.target.value })} />
          </label>
          <label>
            买入逻辑
            <input value={form.buy_logic} onChange={(e) => setForm({ ...form, buy_logic: e.target.value })} placeholder="如：回踩20日线企稳+放量" />
          </label>
          <label>
            计划买入价
            <input value={form.entry_price} onChange={(e) => setForm({ ...form, entry_price: e.target.value })} type="number" placeholder="可空" />
          </label>
          <label>
            止损价
            <input value={form.stop_price} onChange={(e) => setForm({ ...form, stop_price: e.target.value })} type="number" placeholder="必填" />
          </label>
          <label>
            止盈价
            <input value={form.target_price} onChange={(e) => setForm({ ...form, target_price: e.target.value })} type="number" placeholder="可空" />
          </label>
          <label>
            仓位 %
            <input value={form.position_pct} onChange={(e) => setForm({ ...form, position_pct: e.target.value })} type="number" placeholder="如 20" />
          </label>
        </div>
        <button className="run-btn" style={{ padding: '8px 22px', fontSize: 13 }} onClick={create}>创建计划</button>
      </div>

      <div className="cat-tabs" style={{ marginBottom: 14 }}>
        {[
          ['', '全部'],
          ['planned', '计划中'],
          ['executed', '已执行'],
          ['closed', '已平仓'],
          ['abandoned', '已放弃'],
        ].map(([k, label]) => (
          <button key={k} className={`cat-tab ${status === k ? 'active' : ''}`} onClick={() => setStatus(k)}>
            {label}
          </button>
        ))}
      </div>

      {plans.length === 0 && <p className="muted">暂无交易计划。开仓前先写计划，纪律决定盈亏。</p>}
      {plans.map((p) => (
        <PlanRow key={p.id} plan={p} onPick={onPick} onChanged={() => load(status)} />
      ))}
    </>
  )
}

/* ---------------- ④ 持仓集中度监控 ---------------- */

function ConcentrationTab({ onPick }: { onPick: (code: string) => void }) {
  const [data, setData] = useState<ConcentrationData | null>(null)
  const [signals, setSignals] = useState<PositionSignalData | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [c, s] = await Promise.all([api.riskConcentration(), api.riskPositionSignals().catch(() => null)])
      setData(c)
      setSignals(s)
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  // 盘中 2s 实时滚动：持仓现价 + 市值/浮盈/权重重算
  const rt = useRealtimeQuotes((data?.positions ?? []).map((p) => p.symbol))
  const livePositions = (data?.positions ?? []).map((p) => {
    const live = rt[stripPrefix(p.symbol)]
    if (!live || live.close == null || p.buy_price == null || p.buy_price <= 0) return p
    const current = live.close
    const mv = current * p.qty
    const float_pnl = (current - p.buy_price) * p.qty
    const float_pnl_pct = ((current - p.buy_price) / p.buy_price) * 100
    return { ...p, current, mv, float_pnl, float_pnl_pct }
  })
  const liveTotalMv = livePositions.reduce((acc, p) => acc + p.mv, 0)

  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}

      <div className="panel" style={{ marginBottom: 16 }}>
        <h3 className="panel-title">集中度状态（阈值：单票&gt;30% · 单行业&gt;50%）</h3>
        <div className="bt-stats">
          <div className="bt-stat">
            <span className="bt-label">持仓总市值</span>
            <span className="bt-value">{money(liveTotalMv)}</span>
          </div>
          <div className="bt-stat">
            <span className="bt-label">最大单票权重</span>
            <span className={`bt-value ${data?.max_stock && data.max_stock.weight > 30 ? 'up' : ''}`}>
              {data?.max_stock ? `${data.max_stock.name} ${fmt(data.max_stock.weight)}%` : '--'}
            </span>
          </div>
          <div className="bt-stat">
            <span className="bt-label">最大行业权重</span>
            <span className={`bt-value ${data?.max_industry && data.max_industry.weight > 50 ? 'up' : ''}`}>
              {data?.max_industry ? `${data.max_industry.industry} ${fmt(data.max_industry.weight)}%` : '--'}
            </span>
          </div>
        </div>

        {data && data.stock_warnings.length > 0 && (
          <div className="error-banner" style={{ marginTop: 12, marginBottom: 8 }}>
            ⚠ 单票超 30%：{data.stock_warnings.map((w) => `${w.name}(${w.symbol}) ${fmt(w.weight)}%`).join('、')} — 建议分批减仓分散风险
          </div>
        )}
        {data && data.industry_warnings.length > 0 && (
          <div className="error-banner" style={{ marginTop: 8, marginBottom: 0 }}>
            ⚠ 单行业超 50%：{data.industry_warnings.map((w) => `${w.industry} ${fmt(w.weight)}%`).join('、')} — 行业黑天鹅风险高
          </div>
        )}
        {data && data.stock_warnings.length === 0 && data.industry_warnings.length === 0 && (
          <p className="strategy-monitor normal" style={{ marginTop: 10, marginBottom: 0 }}>✓ 集中度健康，无超阈值持仓</p>
        )}
        <p className="risk-note" style={{ marginBottom: 0 }}>基于模拟盘持仓计算；真实持仓建议同步到模拟盘以获得准确提醒。</p>
      </div>

      <div className="panel">
        <h3 className="panel-title">持仓明细</h3>
        {!data || data.positions.length === 0 ? (
          <p className="muted">暂无持仓（在模拟盘开仓后此处自动汇总）。</p>
        ) : (
          <div className="screener-table">
            <div className="srow thead" style={{ gridTemplateColumns: '100px 80px 1fr 90px 80px 70px' }}>
              <span>名称</span>
              <span>行业</span>
              <span>市值</span>
              <span>权重</span>
              <span>浮盈亏</span>
              <span>现价</span>
            </div>
            {livePositions.map((p) => (
              <div className="srow" key={p.id} style={{ gridTemplateColumns: '100px 80px 1fr 90px 80px 70px', cursor: 'pointer' }} onClick={() => onPick(p.symbol)}>
                <span className="sname">{p.name}</span>
                <span className="muted" style={{ fontSize: 12 }}>{p.industry || '—'}</span>
                <span>{money(p.mv)}</span>
                <span className={p.mv / (liveTotalMv || 1) * 100 > 30 ? 'up' : ''} style={{ fontWeight: 700 }}>
                  {fmt(p.mv / (liveTotalMv || 1) * 100)}%
                </span>
                <span className={cls(p.float_pnl)}>{p.float_pnl > 0 ? '+' : ''}{fmt(p.float_pnl_pct)}%</span>
                <span>{fmt(p.current)}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 持仓卖出信号 */}
      <div className="panel" style={{ marginTop: 16 }}>
        <div className="panel-title-row">
          <h3 className="panel-title">持仓卖出信号</h3>
          {signals && <span className="muted" style={{ fontSize: 12 }}>检查 {signals.checked} 只 · 情绪阶段 {signals.emotion_phase || '—'}</span>}
        </div>
        {!signals ? (
          <p className="muted">暂无信号（加载失败或未检查）。</p>
        ) : signals.signals.length === 0 ? (
          <p className="muted">当前无卖出信号（趋势/移动止损/止损价/情绪退潮/临近止盈均未触发）。</p>
        ) : (
          <div className="screener-table">
            <div className="srow thead" style={{ gridTemplateColumns: '110px 90px 1fr' }}>
              <span>股票</span>
              <span>信号</span>
              <span>说明</span>
            </div>
            {signals.signals.map((sg, i) => (
              <div className="srow" key={`${sg.symbol}-${sg.signal_type}-${i}`} style={{ gridTemplateColumns: '110px 90px 1fr', cursor: 'pointer' }} onClick={() => onPick(sg.symbol)}>
                <span className="sname">{sg.name}</span>
                <span className={`strategy-monitor ${sg.level === 'danger' ? 'fail' : sg.level === 'warn' ? 'decay' : 'normal'}`} style={{ marginTop: 0, padding: '2px 6px', textAlign: 'center' }}>
                  {sg.label}
                </span>
                <span className="muted" style={{ fontSize: 11, whiteSpace: 'normal' }}>{sg.detail}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  )
}

/* ---------------- 页面外壳 ---------------- */

export default function RiskPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [tab, setTab] = useState<Tab>('dashboard')

  const tabs: [Tab, string][] = [
    ['dashboard', '年度收益'],
    ['drawdown', '回撤预警'],
    ['plans', '交易计划'],
    ['concentration', '持仓集中度'],
  ]

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">风控中心</span>
          <span className="stock-code">P0 · 少亏优先：仓位 / 回撤 / 计划 / 集中度</span>
        </div>
      </header>

      <div className="cat-tabs" style={{ marginBottom: 16 }}>
        {tabs.map(([k, label]) => (
          <button key={k} className={`cat-tab ${tab === k ? 'active' : ''}`} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </div>

      {tab === 'dashboard' && <DashboardTab />}
      {tab === 'drawdown' && <DrawdownTab />}
      {tab === 'plans' && <PlansTab onPick={onPick} />}
      {tab === 'concentration' && <ConcentrationTab onPick={onPick} />}
    </div>
  )
}

import { useEffect, useState } from 'react'
import { api, type MorningDayResult, type MorningResult } from '../api/client'
import { stripPrefix, useRealtimeQuotes } from '../hooks/useRealtimeQuotes'
import { SkeletonCard } from './Skeleton'
import { EmptyState } from './EmptyState'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

const SUGG_CLS: Record<string, string> = {
  重点布局: 'sugg-hot',
  关注: 'sugg-watch',
  观察: 'sugg-observe',
}

export default function MorningPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [result, setResult] = useState<MorningResult | null>(null)
  const [day, setDay] = useState<MorningDayResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  // 历史复盘浏览
  const [viewDate, setViewDate] = useState('') // '' = 今日；非空 = 历史某日
  const [viewReport, setViewReport] = useState<MorningResult | null>(null)
  const [pickDate, setPickDate] = useState('')
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyEmpty, setHistoryEmpty] = useState(false)

  function loadToday() {
    let cancelled = false
    setLoading(true)
    setError('')
    setViewDate('')
    setViewReport(null)
    setHistoryEmpty(false)
    api
      .morningScreen(12)
      .then((r) => !cancelled && setResult(r))
      .catch((e: unknown) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => !cancelled && setLoading(false))
    // 当日收盘表现（15:00 后自动统计）
    api
      .morningDay()
      .then((d) => !cancelled && setDay(d))
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }

  useEffect(() => loadToday(), [])

  function loadHistory(date: string) {
    if (!date) return
    setViewDate(date)
    setViewReport(null)
    setHistoryLoading(true)
    setHistoryEmpty(false)
    api
      .morningScreen(12, date)
      .then((r) => {
        if (!r || r.status === 'no_data' || r.is_trade_day === false) {
          setHistoryEmpty(true)
        } else {
          setViewReport(r)
        }
      })
      .catch(() => setHistoryEmpty(true))
      .finally(() => setHistoryLoading(false))
  }

  const isHistory = viewDate !== ''
  const active = isHistory ? viewReport : result

  // 盘中 2s 实时滚动：入选股票现价跳动（覆盖"竞价"快照；历史视图不滚动）
  const rt = useRealtimeQuotes(!isHistory ? (active?.results.map((r) => r.symbol) ?? []) : [])

  const renderHeader = (
    <header className="stock-topbar">
      <button className="back-btn" onClick={onBack}>← 大盘</button>
      <div className="stock-title">
        <span className="stock-name">早盘宝 <span className="muted text-xs">(盘前宝)</span></span>
        <span className="stock-code">{isHistory ? `历史 · ${viewDate}` : '集合竞价选股 · 每日 09:26 推送 · 盘前结果当日锁定'}</span>
      </div>
      <div className="flex gap-2 items-center ml-auto">
        <span className="hz-badge hz-short">短线</span>
        <span className="status-pill">{isHistory ? '历史回看' : '竞价分析'}</span>
      </div>
    </header>
  )

  const renderHistoryBar = (
    <div className="panel panel-spaced pad-10-14">
      <div className="history-bar">
        <span className="muted text-md">📜 历史早盘宝</span>
        <input type="date" value={pickDate} onChange={(e) => setPickDate(e.target.value)} />
        <button className="mini-btn" disabled={!pickDate || historyLoading} onClick={() => loadHistory(pickDate)}>
          查看
        </button>
        {isHistory && (
          <button className="mini-btn" disabled={historyLoading} onClick={() => { setPickDate(''); loadToday() }}>
            ↺ 返回今日
          </button>
        )}
      </div>
    </div>
  )

  if (loading || historyLoading) {
    return (
      <div className="page loading">
        {renderHeader}
        {renderHistoryBar}
        <SkeletonCard rows={4} />
        <SkeletonCard rows={3} />
      </div>
    )
  }

  if (isHistory && historyEmpty) {
    return (
      <div className="page">
        {renderHeader}
        {renderHistoryBar}
        <div className="panel mt-4">
          <EmptyState
            icon="📭"
            title={`早盘宝 · ${viewDate}`}
            desc="该日期无早盘宝数据（非交易日，或当日 9:26 服务未运行导致未生成）。每日 9:26 自动生成后落盘锁定，可随时回看。"
          />
        </div>
      </div>
    )
  }

  if (!active) {
    return (
      <div className="page">
        {renderHeader}
        {renderHistoryBar}
        <div className="error-banner">⚠ {error || '数据加载失败'}</div>
      </div>
    )
  }

  return (
    <div className="page">
      {renderHeader}
      {renderHistoryBar}

      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 非交易日提示 */}
      {active?.is_trade_day === false && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">早盘宝 · {active.date}</h3>
          <p className="muted p-3">
            📅 今日非交易日（周末/节假日），不产生选股数据。下一交易日 9:26 自动生成并推送。
          </p>
        </div>
      )}

      {/* 集合竞价未开始提示 */}
      {active?.status === 'pending' && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">早盘宝 · {active.date}</h3>
          <p className="muted p-3">
            ⏰ 今日为交易日，但集合竞价尚未开始（{active.available_time || '9:25'} 前无有效竞价数据）——
            当前快照为上一交易日数据，不生成"今日"选股。请在 {active.available_time || '9:25'} 后刷新查看（9:26 自动生成并推送）。
          </p>
        </div>
      )}

      {/* 错过竞价窗口提示（宁缺毋滥：竞价数据不可回放，不补生成） */}
      {active?.status === 'missed' && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">早盘宝 · {active.date}</h3>
          <p className="muted p-3">
            🚫 今日错过竞价生成窗口（{active.available_time || '09:25-09:45'}）——当日服务未在窗口期运行
            （如早晨未开机、下午才开机）。竞价数据不可回放，按"宁缺毋滥"原则**当日不补生成**，无选股结果。
            明日 9:26 将自动生成并推送。
          </p>
        </div>
      )}

      {/* 情绪闸门拦截（D8①：冰点/退潮不选股，空仓即最大止损） */}
      {active?.status === 'emotion_blocked' && (
        <div className="panel panel-spaced" style={{ borderColor: 'var(--warning)' }}>
          <h3 className="panel-title">早盘宝 · {active.date} · 今日暂停选股</h3>
          <p className="muted p-3">
            🛑 今日市场情绪偏冷（{active.emotion_phase || '退潮'} · {active.emotion_score != null ? `${active.emotion_score} 分` : '数据缺失'}），
            <b>今日暂停早盘选股</b>。冰点/退潮期出手胜率不足 30%，<b>空仓等待就是最好的防守</b>。
            参考：昨日涨停 {active.limit_up_count ?? '--'} 只 / 跌停 {active.limit_down_count ?? '--'} 只，昨日涨停今日平均 {active.prev_limit_up_avg_pct != null ? `${active.prev_limit_up_avg_pct}%` : '--'}。
            建议：今日不建新仓；明日 9:26 早盘宝会自动重新评估，情绪回暖后恢复推送。
          </p>
        </div>
      )}

      {/* 赚钱效应闸门（选股前必看） */}
      {active?.gate && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">赚钱效应闸门</h3>
          <div className={`money-gate money-gate-${active.gate.gate}${active.gate.is_reference ? ' money-gate-reference' : ''}`}>
            <span className="money-gate-dot" />
            <div className="money-gate-main">
              <span className="money-gate-label">
                {active.gate.label}
                {active.gate.is_reference && <span className="reference-badge">参考</span>}
              </span>
              <span className="money-gate-advice">{active.gate.advice}</span>
              {active.gate.is_reference && active.gate.reference_note && (
                <span className="money-gate-reference-note">⏱ {active.gate.reference_note}</span>
              )}
            </div>
          </div>
        </div>
      )}

      {/* 概览 */}
      {active && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">
            今日扫描 · {active.date} {active.generated_at.slice(11, 19)}
          </h3>
          <div className="bt-stats">
            <div className="bt-stat">
              <span className="bt-label">扫描股票</span>
              <span className="bt-value">{active.scanned}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">入选股票</span>
              <span className="bt-value">{active.qualified}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">重点布局</span>
              <span className="bt-value up">{active.suggestion_dist['重点布局'] ?? 0}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">关注</span>
              <span className="bt-value" style={{ color: 'var(--accent)' }}>
                {active.suggestion_dist['关注'] ?? 0}
              </span>
            </div>
          </div>
          <div className="hint muted mt-3">
            评分体系：竞价量比(抢筹) + 高开幅度 + 主力资金 + 5日资金趋势(硬门槛) + 多周期涨幅 + 5日启动放量 + 中小市值弹性 + 估值安全垫
          </div>
        </div>
      )}

      {/* 当日收盘表现（15:00 自动统计；历史视图不显示） */}
      {day && !isHistory && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">当日收盘表现 · {day.date}</h3>
          {day.closed === 0 ? (
            <p className="muted">
              今日 {day.picked} 只入选，收盘后 15:00 自动统计当日涨幅（当前为盘中/未收盘数据）。
            </p>
          ) : (
            <>
              <div className="bt-stats mb-2">
                <div className="bt-stat">
                  <span className="bt-label">入选/已收盘</span>
                  <span className="bt-value">{day.picked} / {day.closed}</span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">当日平均涨幅</span>
                  <span className={`bt-value ${(day.avg_pct ?? 0) >= 0 ? 'up' : 'down'}`}>
                    {fmt(day.avg_pct)}%
                  </span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">上涨胜率</span>
                  <span className={`bt-value ${(day.win_rate ?? 0) >= 50 ? 'up' : 'down'}`}>
                    {fmt(day.win_rate)}%
                  </span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">最佳/最差</span>
                  <span className="bt-value">
                    {/* 单 0306 三.2：符号前缀 + 有符号数 → 正号只在 >0 时补，防「+-1.2%」双符号 */}
                    <span className="up">{(day.best ?? 0) > 0 ? '+' : ''}{fmt(day.best)}%</span> / <span className="down">{fmt(day.worst)}%</span>
                  </span>
                </div>
              </div>
              <div className="morning-list">
                {day.items.slice(0, 10).map((it) => (
                  <div key={it.symbol} className="morning-item" onClick={() => onPick(it.symbol)}>
                    <div className="morning-main">
                      <div className="morning-head">
                        <span className="morning-name">{it.name}</span>
                        <span className="morning-code muted">{it.symbol}</span>
                        <span className={`morning-sugg ${SUGG_CLS[it.suggestion] || ''}`}>{it.suggestion}</span>
                      </div>
                    </div>
                    <div className="morning-score-wrap">
                      <div className={`morning-pct ${(it.day_pct ?? 0) >= 0 ? 'up' : 'down'}`}>
                        {it.day_pct != null && it.day_pct > 0 ? '+' : ''}
                        {fmt(it.day_pct)}%
                      </div>
                      <div className="morning-code muted">{fmt(it.day_close)}</div>
                    </div>
                  </div>
                ))}
              </div>
              <div className="hint muted mt-2">
                📊 当日涨幅 = 当日收盘价 vs 早盘竞价参考价。15:00 收盘后自动统计。
              </div>
            </>
          )}
        </div>
      )}

      {/* 胜率验证（保留高胜率能力，清理低胜率能力） */}
      {active?.stats && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">胜率验证（近 60 日，持续积累中）</h3>
          {active.stats.samples === 0 ? (
            <p className="muted">暂无回填样本 —— 每日选股自动记录，之后自动统计真实胜率。</p>
          ) : (
            <>
              <div className="bt-stats mb-2">
                <div className="bt-stat">
                  <span className="bt-label">回填样本</span>
                  <span className="bt-value">{active.stats.overall?.samples}</span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">次日胜率</span>
                  <span className={`bt-value ${(active.stats.overall?.win_1d ?? 0) >= 50 ? 'up' : 'down'}`}>
                    {fmt(active.stats.overall?.win_1d)}%
                  </span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">3日胜率</span>
                  <span className={`bt-value ${(active.stats.overall?.win_3d ?? 0) >= 50 ? 'up' : 'down'}`}>
                    {fmt(active.stats.overall?.win_3d)}%
                  </span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">5日胜率</span>
                  <span className={`bt-value ${(active.stats.overall?.win_5d ?? 0) >= 50 ? 'up' : 'down'}`}>
                    {fmt(active.stats.overall?.win_5d)}%
                  </span>
                </div>
              </div>
              {/* 按因子能力胜率 */}
              {active.stats.by_factor.length > 0 && (
                <div className="screener-table">
                  <div className="srow thead">
                    <span>能力因子</span>
                    <span>样本</span>
                    <span>3日胜率</span>
                    <span>独有区</span>
                    <span>独有3日胜率</span>
                    <span>判定</span>
                  </div>
                  {active.stats.by_factor.map((f) => (
                    <div className="srow" key={f.name}>
                      <span className="sname">{f.name}</span>
                      <span className="muted">{f.samples}</span>
                      <span className={f.win_3d != null && f.win_3d >= 50 ? 'up' : 'down'}>{fmt(f.win_3d)}%</span>
                      <span className="muted">{f.exclusive_samples ?? '--'}</span>
                      <span className={f.exclusive_win_3d != null && f.exclusive_win_3d >= 50 ? 'up' : 'down'}>
                        {fmt(f.exclusive_win_3d)}%
                      </span>
                      <span className={`ability-verdict ${f.verdict || ''}`}>{f.verdict || '--'}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="hint muted mt-3">
                📊 判定逻辑：某能力的「独有区」= 只命中该能力的股票。独有区 3 日胜率 ≥ 整体+5pt = 真补强；≈整体 = 冗余；&lt;整体-5pt = 向下兼容。
              </div>
            </>
          )}
        </div>
      )}

      {/* 结果列表 */}
      {active && (
        <div className="panel">
          <h3 className="panel-title">{isHistory ? `入选 · ${viewDate}` : '今日入选'}（{active.results.length}）</h3>
          <div className="morning-list">
            {active.results.map((r, idx) => (
              <div key={r.symbol} className="morning-item" onClick={() => onPick(r.symbol)}>
                <div className="morning-rank">{idx + 1}</div>
                <div className="morning-main">
                  <div className="morning-head">
                    <span className="morning-name">{r.name}</span>
                    <span className="morning-code muted">{r.symbol}</span>
                    <span className={`morning-sugg ${SUGG_CLS[r.suggestion] || ''}`}>{r.suggestion}</span>
                  </div>
                  <div className="morning-reasons">
                    {r.reasons.map((reason, i) => (
                      <span className="morning-reason" key={i}>▸ {reason}</span>
                    ))}
                  </div>
                  {(r.why_pick || []).length > 0 && (
                    <div className="sr-why">
                      {(r.why_pick || []).map((w, i) => (
                        <div className="sr-why-item" key={i}>↑ {w}</div>
                      ))}
                    </div>
                  )}
                </div>
                <div className="morning-score-wrap">
                  <div className="morning-score">{fmt(r.score)}</div>
                  <div className={`morning-pct ${(rt[stripPrefix(r.symbol)]?.pct_chg ?? r.pct_chg) >= 0 ? 'up' : 'down'}`}>
                    {rt[stripPrefix(r.symbol)]?.pct_chg != null
                      ? `现价 ${rt[stripPrefix(r.symbol)]?.pct_chg! > 0 ? '+' : ''}${fmt(rt[stripPrefix(r.symbol)]?.pct_chg)}%`
                      : `竞价 ${r.pct_chg >= 0 ? '+' : ''}${fmt(r.pct_chg)}%`}
                  </div>
                </div>
              </div>
            ))}
          </div>
          <div className="hint muted mt-3">
            📌 盘前宝：当日 09:25 后选出的股票**当天锁定**，不随盘中数据更新选股（保证盘前选股胜率判定不被盘中选择污染）。现价/涨跌随盘中实时滚动仅供参考。⚠ 不构成投资建议。
          </div>
        </div>
      )}
    </div>
  )
}


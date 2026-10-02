import { useEffect, useState } from 'react'
import { api, type DailyReport, type EvolutionDashboard, type MasterDashboard, type MorningDayResult, type MorningStats, type OperationForecast } from '../api/client'
import { SkeletonCard, SkeletonList } from './Skeleton'
import { EmptyState } from './EmptyState'
import E3Dashboard from './E3Dashboard'
import ErrorBoundary from './ErrorBoundary'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

const DIR_LABEL: Record<string, string> = { buy: '买入', sell: '卖出', hold: '观望' }

/** 操作级别 → CSS 类（danger 红 / warn 橙 / info 灰 / good 绿 / build 金） */
const OP_CLS: Record<string, string> = {
  danger: 'op-danger',
  warn: 'op-warn',
  info: 'op-info',
  good: 'op-good',
  build: 'op-build',
}

const ENV_CLS: Record<string, string> = { 牛: 'up', 熊: 'down', 震荡: 'flat' }

/** 进化权重徽标：强化(≥1.3,金) / 稳定(1.0,蓝) / 观察(0.5~1,灰) / 淘汰(<0.5,红) */
function WeightBadge({ weight }: { weight?: number | null }) {
  if (weight === undefined || weight === null || Number.isNaN(weight)) return null
  let label = '稳定'
  let cls = 'wb-稳定'
  if (weight >= 1.3) {
    label = '⚡强化'
    cls = 'wb-强化'
  } else if (weight >= 1.0) {
    label = '稳定'
    cls = 'wb-稳定'
  } else if (weight >= 0.5) {
    label = '观察'
    cls = 'wb-观察'
  } else {
    label = '⛔淘汰'
    cls = 'wb-淘汰'
  }
  return <span className={`weight-badge ${cls}`}>{label}</span>
}

/** 胜率达标进度状态 → CSS 类（达标绿 / 接近达标黄 / 待提升红） */
function goalCls(status?: string): string {
  if (status === '达标') return 'goal-ok'
  if (status === '接近达标') return 'goal-near'
  return 'goal-far'
}

export default function ReportPage({ onBack, onPick, onTail }: { onBack: () => void; onPick: (code: string) => void; onTail?: () => void }) {
  const [report, setReport] = useState<DailyReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [morningStats, setMorningStats] = useState<MorningStats | null>(null)
  const [morningDay, setMorningDay] = useState<MorningDayResult | null>(null)
  // 操作预判（独立轻量接口，秒回；避免复盘文件缓存未含该字段）
  const [forecast, setForecast] = useState<OperationForecast | null>(null)
  // 策略自我进化
  const [evolution, setEvolution] = useState<EvolutionDashboard | null>(null)
  // 策略进化中枢（终极策略/权重/轮次）
  const [master, setMaster] = useState<MasterDashboard | null>(null)

  // ============ 历史复盘浏览 ============
  const [viewDate, setViewDate] = useState('') // '' = 今日；非空 = 正在查看历史某日
  const [viewReport, setViewReport] = useState<DailyReport | null>(null) // 历史日复盘数据
  const [pickDate, setPickDate] = useState('') // 日期选择器输入值
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyEmpty, setHistoryEmpty] = useState(false) // 该日期无复盘数据

  // 加载今日复盘 + 辅助数据（也用于「返回今日」）
  function loadToday() {
    setLoading(true)
    setError('')
    setViewDate('')
    setViewReport(null)
    setHistoryEmpty(false)
    api
      .dailyReport()
      .then((r) => setReport(r))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false))
    api.operationForecast().then((f) => setForecast(f)).catch(() => undefined)
    api.evolutionDashboard().then((e) => setEvolution(e)).catch(() => undefined)
    api.evolutionMaster().then((m) => setMaster(m)).catch(() => undefined)
    // 早盘宝胜率 + 当日表现
    api.morningStats(60).then((s) => setMorningStats(s)).catch(() => undefined)
    api.morningDay().then((d) => setMorningDay(d)).catch(() => undefined)
  }

  useEffect(() => {
    loadToday()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 查看历史某日复盘（后端 GET /api/v1/reports/daily?date=YYYY-MM-DD）
  function loadHistory(date: string) {
    if (!date) return
    setViewDate(date)
    setViewReport(null)
    setHistoryLoading(true)
    setHistoryEmpty(false)
    api
      .dailyReport(date)
      .then((r) => {
        if (!r || r.is_ready === false) {
          setHistoryEmpty(true) // 空 / 未生成 → 该日期无复盘数据
        } else {
          setViewReport(r)
        }
      })
      .catch(() => setHistoryEmpty(true))
      .finally(() => setHistoryLoading(false))
  }

  const isHistory = viewDate !== ''
  // 历史视图：forecast 用历史复盘内嵌字段（可能没有）；evolution 面板保留显示最新
  const activeReport = isHistory ? viewReport : report
  const activeForecast = isHistory ? (viewReport?.forecast ?? null) : forecast

  // ============ 页头 + 历史复盘选择栏（所有视图共用） ============
  const renderHeader = (
    <header className="stock-topbar">
      <button className="back-btn" onClick={onBack}>← 大盘</button>
      <div className="stock-title">
        <span className="stock-name">{isHistory ? '历史复盘' : '每日复盘'} · {isHistory ? viewDate : (report?.date ?? '')}</span>
        <span className="stock-code">生成于 {((activeReport?.generated_at || '')).slice(11, 19) || '--'}</span>
      </div>
    </header>
  )

  const renderHistoryBar = (
    <div className="panel panel-spaced" style={{ padding: '10px 14px' }}>
      <div className="history-bar">
        <span className="muted text-md">📜 历史复盘</span>
        <input
          type="date"
          value={pickDate}
          onChange={(e) => setPickDate(e.target.value)}
        />
        <button className="mini-btn" disabled={!pickDate || historyLoading} onClick={() => loadHistory(pickDate)}>
          查看
        </button>
        {isHistory && (
          <button className="mini-btn" disabled={historyLoading} onClick={() => { setPickDate(''); loadToday() }}>
            ↺ 返回今日
          </button>
        )}
        {isHistory && !historyLoading && !historyEmpty && (
          <span className="muted text-sm">正在查看 {viewDate} 复盘 · 进化面板为最新数据</span>
        )}
      </div>
    </div>
  )

  // ============ 历史空态：该日期无复盘数据 ============
  if (isHistory && !historyLoading && historyEmpty) {
    return (
      <div className="page">
        {renderHeader}
        {renderHistoryBar}
        <div className="panel mt-4">
          <EmptyState
            icon="📭"
            title={`历史复盘 · ${viewDate}`}
            desc="该日期无复盘数据（非交易日或该日复盘尚未生成）。"
          />
        </div>
      </div>
    )
  }

  // ============ 加载中（今日首次生成 / 历史日期加载） ============
  if (loading || historyLoading) {
    return (
      <div className="page">
        {renderHeader}
        <SkeletonCard rows={3} />
        <SkeletonCard rows={4} />
        <SkeletonList rows={5} />
        <SkeletonCard rows={3} />
      </div>
    )
  }

  // ============ 报告缺失（今日无报告 或 历史无数据） ============
  if (!activeReport) {
    return (
      <div className="page">
        {renderHeader}
        {renderHistoryBar}
        <div className="error-banner">⚠ {error || '报告生成失败'}</div>
      </div>
    )
  }

  // 收盘前：复盘未就绪（仅今日；历史视图跳过，用 viewReport 渲染）
  if (!isHistory && report && report.is_ready === false) {
    return (
      <div className="page">
        {renderHeader}
        {renderHistoryBar}
        <div className="panel mt-4">
          <h3 className="panel-title">每日复盘 · {report.date}</h3>
          <p className="muted p-3">
            {report.reason === '非交易日'
              ? '📅 今日非交易日，不生成复盘。'
              : '⏰ 复盘在收盘后（15:00）生成，盘中不展示复盘数据，保证内容准确。收盘后刷新即可查看。'}
          </p>
        </div>
      </div>
    )
  }

  // 走到此处 activeReport 必非空（今日分支已检查 report；历史分支已排除空态）
  const ar = activeReport as DailyReport
  const m = ar.market
  const signals = ar.signals || []
  const watch = ar.watch || []
  const stats = ar.strategy_stats || []
  // 🔝 强化技能 TOP3（无强化技能时整块不显示）
  const top3 = (evolution?.skills || []).filter((s) => s.status === '强化').slice(0, 3)

  return (
    <div className="page">
      {renderHeader}
      {renderHistoryBar}

      {/* ============ 操作预判（复盘核心：信号 → 操作，收盘后生成；历史视图有内嵌 forecast 才显示） ============ */}
      {activeForecast && activeForecast.is_ready !== false && (
        <div className="panel forecast-panel panel-spaced">
          <div className="panel-title-row">
            <h3 className="panel-title">🎯 操作预判 · 信号出现时该做什么</h3>
            <span className="muted text-sm">
              生成于 {(activeForecast.generated_at || '').slice(11, 19) || '--'} · 结合六维信号/趋势共振/持仓信号/环境乘数
            </span>
          </div>

          {/* ① 大盘操作总纲 */}
          <div className="forecast-guide">
            <div className={`forecast-guide-summary env-${ENV_CLS[activeForecast.market_guide.env] || 'flat'}`}>
              <span className="guide-env-tag">{activeForecast.market_guide.env || '环境'}</span>
              {activeForecast.market_guide.summary}
            </div>
            <div className="forecast-type-grid">
              {activeForecast.market_guide.stock_type_advice.map((t) => (
                <div className="forecast-type-item" key={t.type}>
                  <span className="forecast-type-name">{t.type}</span>
                  <span className="forecast-type-advice">{t.advice}</span>
                </div>
              ))}
            </div>
          </div>

          {/* ② 持仓操作预判 */}
          {activeForecast.positions.length > 0 && (
            <div className="forecast-section">
              <h4 className="forecast-section-title">💼 当前持仓操作预判（{activeForecast.positions.length}）</h4>
              <div className="screener-table">
                <div className="srow thead">
                  <span>名称</span>
                  <span>现价/成本</span>
                  <span>浮盈亏</span>
                  <span>操作</span>
                  <span>周期</span>
                  <span>触发信号 / 操作说明</span>
                </div>
                {activeForecast.positions.map((p) => (
                  <div key={p.symbol} className="srow" style={{ cursor: 'pointer' }} onClick={() => onPick(p.symbol)}>
                    <span className="sname">{p.name} <span className="muted text-xs">{p.symbol}</span></span>
                    <span className="muted">{fmt(p.close)} / {fmt(p.buy_price)}</span>
                    <span className={cls(p.float_pnl_pct)}>{p.float_pnl_pct != null && p.float_pnl_pct > 0 ? '+' : ''}{fmt(p.float_pnl_pct)}%</span>
                    <span>
                      <span className={`op-badge ${OP_CLS[p.operation_level] || ''}`}>{p.operation}</span>
                    </span>
                    <span>
                      {p.horizon && <span className={`hz-badge hz-${p.horizon.key}`}>{p.horizon.label}</span>}
                    </span>
                    <span className="shits muted ws-normal">
                      {(p.signals || []).length > 0 && <span className="op-signal-tag">{p.signals.join('、')}</span>}
                      {' '}{p.advice}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* ③ 建仓候选（早盘宝 + 盘尾宝 二次分析，按行业分组 + 质量分排序） */}
          <div className="forecast-section">
            <h4 className="forecast-section-title">
              ⭐ 建仓候选 · 早盘宝/盘尾宝二次分析（{activeForecast.candidates.length}）
            </h4>
            {activeForecast.candidates.length === 0 ? (
              <p className="muted">无可候选建仓股票 —— 宁缺毋滥，没有合适的机会就空仓等待。</p>
            ) : (
              (() => {
                // 按行业分组（无行业归"未分类"）
                const groups = new Map<string, typeof activeForecast.candidates>()
                for (const c of activeForecast.candidates) {
                  const key = c.board || '未分类'
                  if (!groups.has(key)) groups.set(key, [])
                  groups.get(key)!.push(c)
                }
                // 组内按 build_score 降序；组间按组内最佳 build_score 降序（数据化排序）
                const bestOf = (arr: typeof activeForecast.candidates) =>
                  Math.max(...arr.map((c) => c.build_score ?? -1))
                const groupList = [...groups.entries()]
                  .map(([board, arr]) => ({ board, arr: [...arr].sort((a, b) => (b.build_score ?? -1) - (a.build_score ?? -1)) }))
                  .sort((a, b) => bestOf(b.arr) - bestOf(a.arr))
                return (
                  <div className="candidate-groups">
                    {groupList.map(({ board, arr }) => {
                      const bestScore = bestOf(arr)
                      const buildCount = arr.filter((c) => c.build_position).length
                      return (
                        <div className="candidate-group" key={board}>
                          <div className="candidate-group-head">
                            <span className="candidate-group-name">🏭 {board}</span>
                            <span className="candidate-group-meta muted">
                              {arr.length} 只 · 最佳质量分 {bestScore >= 0 ? fmt(bestScore) : '--'}
                              {buildCount > 0 && <span className="op-badge op-build ml-2 text-sm">⭐建仓 {buildCount}</span>}
                            </span>
                          </div>
                          <div className="candidate-list">
                            {arr.map((c) => (
                              <div
                                key={`${c.source}-${c.symbol}`}
                                className={`candidate-card ${c.build_position ? 'candidate-build' : ''}`}
                                style={{ cursor: 'pointer' }}
                                onClick={() => onPick(c.symbol)}
                              >
                                <div className="candidate-head">
                                  <span className="candidate-source">{c.source}</span>
                                  {c.data_date && <span className="candidate-source" style={{ opacity: 0.7 }}>{c.data_date}</span>}
                                  <span className="candidate-name">{c.name}</span>
                                  <span className="candidate-code muted">{c.symbol}</span>
                                  <span className="candidate-market muted">{c.market}</span>
                                  {c.horizon && <span className={`hz-badge hz-${c.horizon.key}`}>{c.horizon.label}</span>}
                                  <span className={`op-badge ${OP_CLS[c.operation_level] || ''} ${c.build_position ? 'op-badge-build' : ''}`}>
                                    {c.build_position ? '⭐ ' : ''}{c.operation}
                                  </span>
                                  {c.build_score != null && (
                                    <span className={`candidate-score build-score-${c.build_score >= 62 ? 'high' : c.build_score >= 50 ? 'mid' : 'low'}`}>
                                      质量分 {fmt(c.build_score)}
                                    </span>
                                  )}
                                </div>
                                {c.horizon && <div className="hz-advice mt-2">📅 {c.horizon.advice}</div>}
                                {c.backtest && c.backtest.trade_count >= 3 && (
                                  <div className="candidate-bt">
                                    <span className={`bt-chip ${(c.backtest.win_rate ?? 0) >= 50 ? 'bt-good' : (c.backtest.win_rate ?? 0) >= 40 ? 'bt-mid' : 'bt-bad'}`}>
                                      历史回测 {fmt(c.backtest.win_rate)}% 胜率 · {c.backtest.trade_count} 笔
                                    </span>
                                    <span className="bt-chip muted-chip">
                                      盈亏比 {fmt(c.backtest.profit_factor)} · 最大回撤 {fmt(c.backtest.max_drawdown)}%
                                    </span>
                                  </div>
                                )}
                                {(c.logic || []).length > 0 && (
                                  <div className="candidate-logic">
                                    {(c.logic || []).map((l, i) => (
                                      <span className="candidate-logic-item" key={i}>▸ {l}</span>
                                    ))}
                                  </div>
                                )}
                                <div className="candidate-advice">{c.advice}</div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )
              })()
            )}
            <div className="hint muted mt-2">
              ⭐建议建仓 = 建仓质量分≥62（六维信号 + 趋势共振 + 盈亏比 + <b>个股历史回测胜率</b> + 技术/资金双确认 五维证据融合，熊市自动提高门槛）；历史回测胜率&lt;40% 的候选直接排除；无合适标的时宁可空仓。仅供参考，不构成投资建议。
            </div>
          </div>
        </div>
      )}

      {/* 市场概览 */}
      {m && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">市场概览</h3>
          <div className="bt-stats">
            <div className="bt-stat">
              <span className="bt-label">市场温度</span>
              <span className="bt-value">{fmt(m.temperature.score)} · {m.temperature.label}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">上涨 / 下跌</span>
              <span className="bt-value"><span className="up">{m.breadth.up}</span> / <span className="down">{m.breadth.down}</span></span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">涨停 / 跌停</span>
              <span className="bt-value"><span className="up">{m.breadth.limit_up}</span> / <span className="down">{m.breadth.limit_down}</span></span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">活跃度</span>
              <span className="bt-value">{fmt(m.breadth.activity)}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">上证指数</span>
              <span className={`bt-value ${cls(m.indexes[0]?.pct_chg)}`}>
                {fmt(m.indexes[0]?.close)}
                <span className="text-base"> ({m.indexes[0]?.pct_chg ?? 0}%)</span>
              </span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">创业板指</span>
              <span className={`bt-value ${cls(m.indexes[2]?.pct_chg)}`}>
                {fmt(m.indexes[2]?.close)}
                <span className="text-base"> ({m.indexes[2]?.pct_chg ?? 0}%)</span>
              </span>
            </div>
          </div>
        </div>
      )}

      {/* 早盘宝胜率（能力验证） */}
      {(morningStats || morningDay) && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">早盘宝胜率验证</h3>
          {morningDay && morningDay.closed > 0 && (
            <div className="bt-stats mb-2">
              <div className="bt-stat">
                <span className="bt-label">当日入选/收盘</span>
                <span className="bt-value">{morningDay.picked} / {morningDay.closed}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">当日平均涨幅</span>
                <span className={`bt-value ${(morningDay.avg_pct ?? 0) >= 0 ? 'up' : 'down'}`}>
                  {fmt(morningDay.avg_pct)}%
                </span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">当日上涨胜率</span>
                <span className={`bt-value ${(morningDay.win_rate ?? 0) >= 50 ? 'up' : 'down'}`}>
                  {fmt(morningDay.win_rate)}%
                </span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">最佳/最差</span>
                <span className="bt-value">
                  {/* 单 0306 三.2：正号只在 >0 时补，防「+-1.2%」双符号 */}
                  <span className="up">{(morningDay.best ?? 0) > 0 ? '+' : ''}{fmt(morningDay.best)}%</span> / <span className="down">{fmt(morningDay.worst)}%</span>
                </span>
              </div>
            </div>
          )}
          {morningStats && morningStats.samples > 0 && (
            <div className="screener-table">
              <div className="srow thead">
                <span>能力因子</span>
                <span>样本</span>
                <span>1日胜率</span>
                <span>3日胜率</span>
                <span>5日胜率</span>
                <span>3日均收益</span>
              </div>
              {morningStats.by_factor.map((f) => (
                <div className="srow" key={f.name}>
                  <span className="sname">{f.name}</span>
                  <span className="muted">{f.samples}</span>
                  <span className={f.win_1d != null && f.win_1d >= 50 ? 'up' : 'down'}>{fmt(f.win_1d)}%</span>
                  <span className={f.win_3d != null && f.win_3d >= 50 ? 'up' : 'down'}>{fmt(f.win_3d)}%</span>
                  <span className={f.win_5d != null && f.win_5d >= 50 ? 'up' : 'down'}>{fmt(f.win_5d)}%</span>
                  <span className={f.avg_3d != null && f.avg_3d >= 0 ? 'up' : 'down'}>{fmt(f.avg_3d)}%</span>
                </div>
              ))}
            </div>
          )}
          {(!morningStats || morningStats.samples === 0) && (!morningDay || morningDay.closed === 0) && (
            <p className="muted">暂无样本 —— 早盘宝每日选股自动记录，收盘后自动统计，持续积累胜率数据。</p>
          )}
          <div className="hint muted mt-2">
            📊 3日胜率 ≥55% 的能力保留加强；&lt;45% 降权清理。数据每日自动积累。
          </div>
        </div>
      )}

      {/* 今日信号 */}
      <div className="panel panel-spaced">
        <h3 className="panel-title">今日信号（{signals.length}）</h3>
        {signals.length === 0 && <p className="muted">今日无突出信号（市场环境偏弱）</p>}
        <div className="screener-table">
          <div className="srow thead">
            <span>代码</span>
            <span>名称</span>
            <span>信号</span>
            <span>精选分</span>
            <span>趋势</span>
            <span>精选理由</span>
          </div>
          {signals.map((s) => (
            <div key={s.ts_code} className="srow" style={{ cursor: 'pointer' }} onClick={() => onPick(s.symbol)}>
              <span className="muted">{s.symbol}</span>
              <span className="sname">
                {s.name}
                <WeightBadge weight={s.weight} />
              </span>
              <span className={s.direction === 'buy' ? 'up' : s.direction === 'sell' ? 'down' : 'flat'}>
                {DIR_LABEL[s.direction] || s.direction}
              </span>
              <span className="score-badge">{s.refine_score ?? '--'}</span>
              <span className="muted text-base">{s.trend_label || s.trend}</span>
              <span className="shits muted">{((s.reasons || s.hits) || []).slice(0, 2).join(' · ')}</span>            </div>
          ))}
        </div>
      </div>

      {/* 明日关注（多源组合：趋势/反转/动能） */}
      <div className="panel panel-spaced">
        <div className="panel-title-row">
          <h3 className="panel-title">明日关注（{watch.length}）</h3>
          <button className="mini-btn" onClick={onTail}>盘尾宝 →</button>
        </div>
        <div className="screener-table">
          <div className="srow thead">
            <span>代码</span>
            <span>名称</span>
            <span>来源</span>
            <span>收盘</span>
            <span>涨跌</span>
            <span>理由</span>
          </div>
          {watch.map((w) => (
            <div key={w.ts_code} className="srow" style={{ cursor: 'pointer' }} onClick={() => onPick(w.symbol)}>
              <span className="muted">{w.symbol}</span>
              <span className="sname">{w.name}</span>
              <span>
                <span className={`feature-tag ${w.source?.startsWith('trend') ? '' : w.source?.startsWith('reversal') ? 'tag-reversal' : 'tag-momentum'}`}>
                  {w.source_label || w.source || ''}
                </span>
                <WeightBadge weight={w.weight} />
              </span>
              <span>{fmt(w.close)}</span>
              <span className={cls(w.pct_chg)}>{w.pct_chg > 0 ? '+' : ''}{fmt(w.pct_chg)}%</span>
              <span className="shits muted">{(w.reasons || w.hits || []).join(' · ')}</span>
            </div>
          ))}
        </div>
        <div className="hint muted mt-2">
          📌 明日关注 = 趋势组（突破/低吸/跟随）· 反转组（底部/超跌）· 动能组（涨停梯队/放量强势），收盘后多源生成，随每日复盘更新并记录验证胜率。
        </div>
      </div>

      {/* 策略胜率统计 */}
      <div className="panel">
        <h3 className="panel-title">策略近一年抽样胜率（{stats.length} 个）</h3>
        <div className="bt-stats">
          {stats.map((s) => (
            <div className="bt-stat" key={s.id}>
              <span className="bt-label">{s.name}</span>
              {s.traded ? (
                <>
                  <span className={`bt-value ${(s.avg_return ?? 0) >= 0 ? 'up' : 'down'}`}>
                    {fmt(s.avg_win_rate)}% 胜率
                  </span>
                  <span className="muted text-sm">
                    均收益 {s.avg_return}% · 盈亏比 {fmt(s.avg_profit_factor)} · 交易 {s.total_trades} 笔
                  </span>
                  <span className="muted text-sm">
                    回撤 {fmt(s.avg_max_drawdown)}% · {s.period_days} 天抽样
                  </span>
                </>
              ) : s.error ? (
                <span className="down text-base">⚠ {s.error}</span>
              ) : (
                <span className="muted text-base">样本无交易</span>
              )}
            </div>
          ))}
        </div>
        <div className="hint muted mt-3">
          ⚠ 回测结果仅为历史统计，不构成投资建议。点击任意股票行进入个股分析。
        </div>
      </div>

      {/* 策略自我进化 */}
      <div className="panel mt-4">
        <div className="panel-title-row">
          <h3 className="panel-title">🧬 策略自我进化</h3>
          <span className="muted text-sm">
            每日记录选股 → 回填实际表现 → 提炼胜率/达标率（收盘后自动运行）
          </span>
        </div>
        {/* 🎯 三线达标进度（短线/波段/长线 胜率+盈亏比+E(R) vs 分线目标） */}
        <div className="panel-title-row mt-3 mb-2">
          <h3 className="panel-title">🎯 三线达标进度</h3>
          {/* 口径唯一真相源 = 下方三线卡页脚（DSH 2026-09-11 拍板「标明口径来源」）：
              此处曾硬编码「短线 50% / 波段 45% / 长线 40%」，判据 v2 起短线已**取消胜率门槛**，
              与紧邻卡片的 v2 口径同屏矛盾 → 不再复述数字，只指向卡片页脚。 */}
          <span className="muted text-sm">分线目标与判据版本见下方三线卡页脚（判据 v2）</span>
        </div>
        <ErrorBoundary><E3Dashboard /></ErrorBoundary>
        {evolution && (
          <div className="bt-stats mb-2">
            <div className="bt-stat">
              <span className="bt-label">累计选股记录</span>
              <span className="bt-value">{evolution.total_records}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">已回填表现</span>
              <span className="bt-value">{evolution.filled_records}</span>
            </div>
            <div className="bt-stat">
              <span className="bt-label">提炼技能</span>
              <span className="bt-value">{evolution.skills.length}</span>
            </div>
          </div>
        )}
        {evolution && evolution.skills.length > 0 ? (
          <>
            {/* 🔝 强化技能 TOP3（无强化技能时不显示） */}
            {top3.length > 0 && (
              <div className="evo-top3">
                <div className="evo-top3-title">🔝 强化技能 TOP3</div>
                {top3.map((s, i) => (
                  <div className="evo-top3-item" key={`${s.environment}-${s.strategy_type}`} title={s.description || undefined}>
                    <span className="evo-status evo-强化">TOP{i + 1}</span>{' '}
                    <b>[{s.environment}]</b> {s.strategy_type}：3日胜率 <b>{fmt(s.win_rate_3d)}%</b> / 达标率 <b>{fmt(s.hit_rate_3d)}%</b> / 样本 <b>{s.sample_count}</b>
                  </div>
                ))}
              </div>
            )}
            <div className="screener-table">
              <div className="srow thead">
                <span>环境</span>
                <span>策略</span>
                <span>样本</span>
                <span>3日胜率</span>
                <span>达标率</span>
                <span>均收益</span>
                <span>状态</span>
              </div>
              {evolution.skills.slice(0, 20).map((s, i) => (
                <div className="srow" key={i} title={s.description || undefined}>
                  <span>{s.environment}</span>
                  <span className="sname">{s.strategy_type}</span>
                  <span className="muted">{s.sample_count}</span>
                  <span className={cls(s.win_rate_3d)}>{fmt(s.win_rate_3d)}%</span>
                  <span className={cls(s.hit_rate_3d)}>{fmt(s.hit_rate_3d)}%</span>
                  <span className={cls(s.avg_3d)}>{s.avg_3d != null && s.avg_3d > 0 ? '+' : ''}{fmt(s.avg_3d)}%</span>
                  <span>
                    <span className={`evo-status evo-${s.status}`}>{s.status}</span>
                  </span>
                </div>
              ))}
            </div>
          </>
        ) : (
          <p className="muted p-3">
            技能样本积累中（每日收盘后自动记录，约 10 个交易日可形成有效提炼）。已记录 {evolution?.total_records ?? 0} 条选股。
          </p>
        )}
        {/* 🧠 策略进化中枢：终极策略（环境×板块）+ 权重下发 + 进化轮次 */}
        {master && (master.master_strategies.length > 0 || master.rounds.length > 0 || !!master.goal_progress) && (
          <>
            <div className="panel-title-row mt-4">
              <h3 className="panel-title">🧠 策略进化中枢 · 终极策略</h3>
              <span className="muted text-sm">
                {master.rounds.length > 0 ? `已进化 ${master.rounds.length} 轮` : ''}
              </span>
            </div>
            {/* 🎯 胜率达标进度（3日胜率/达标率 vs 目标线） */}
            {master.goal_progress && (
              <div className="goal-card">
                {master.goal_progress.samples === 0 ? (
                  <div className="goal-item">
                    <span className="goal-item-label">🎯 胜率达标进度</span>
                    <span className="goal-item-value goal-far">样本积累中</span>
                  </div>
                ) : (
                  <>
                    <div className="goal-item">
                      <span className="goal-item-label">3日胜率 vs 达标线 {master.goal_progress.target_win}%</span>
                      <span className={`goal-item-value ${goalCls(master.goal_progress.status)}`}>
                        {fmt(master.goal_progress.win_rate_3d)}% <span className="goal-gap">{master.goal_progress.gap_win != null && master.goal_progress.gap_win > 0 ? '+' : ''}{fmt(master.goal_progress.gap_win)}%</span>
                      </span>
                    </div>
                    <div className="goal-item">
                      <span className="goal-item-label">达标率 vs 达标线 {master.goal_progress.target_hit}%</span>
                      <span className={`goal-item-value ${goalCls(master.goal_progress.status)}`}>
                        {fmt(master.goal_progress.hit_rate_3d)}% <span className="goal-gap">{master.goal_progress.gap_hit != null && master.goal_progress.gap_hit > 0 ? '+' : ''}{fmt(master.goal_progress.gap_hit)}%</span>
                      </span>
                    </div>
                    <div className="goal-item">
                      <span className="goal-item-label">状态 / 样本</span>
                      <span className={`goal-item-value ${goalCls(master.goal_progress.status)}`}>
                        {master.goal_progress.status || '--'} · {master.goal_progress.samples} 样本
                      </span>
                    </div>
                    {/* F7 fix: 口径必须显式标注——同一数字在整体口径=达标率、三线 v2=胜率，语义相反；可折叠小字，默认收起不干扰读数（D3） */}
                    {master.goal_progress.caliber_note && (
                      <details className="goal-note">
                        <summary className="muted text-xs">口径说明{master.goal_progress.caliber ? `（${master.goal_progress.caliber}）` : ''}</summary>
                        <p className="muted text-xs">{master.goal_progress.caliber_note}</p>
                      </details>
                    )}
                  </>
                )}
              </div>
            )}
            {master.master_strategies.length > 0 && (
              <div className="screener-table">
                <div className="srow thead">
                  <span>环境</span>
                  <span>板块</span>
                  <span>策略</span>
                  <span>样本</span>
                  <span>3日胜率</span>
                  <span>达标率</span>
                  <span>状态/权重</span>
                </div>
                {master.master_strategies.slice(0, 15).map((m, i) => (
                  <div className="srow" key={i} title={m.advice}>
                    <span>{m.environment}</span>
                    <span className="sname">{m.board}</span>
                    <span>{m.strategy_name}</span>
                    <span className="muted">{m.sample_count}</span>
                    <span className={cls(m.win_rate_3d)}>{fmt(m.win_rate_3d)}%</span>
                    <span className={cls(m.hit_rate_3d)}>{fmt(m.hit_rate_3d)}%</span>
                    <span>
                      <span className={`evo-status evo-${m.status}`}>{m.status}</span>{' '}
                      <span className="muted text-sm">×{m.weight}</span>
                    </span>
                  </div>
                ))}
              </div>
            )}
            {/* 权重下发表（返回选股功能的闭环） */}
            {master.skill_weights.length > 0 && (
              <>
                <div className="hint muted mt-3 mb-2">
                  ⚖️ 已下发下一轮选股的权重（选股器/明日关注读取应用）
                </div>
                <div className="screener-table">
                  <div className="srow thead">
                    <span>环境</span>
                    <span>策略</span>
                    <span>样本</span>
                    <span>3日胜率</span>
                    <span>权重</span>
                    <span>状态</span>
                  </div>
                  {master.skill_weights.slice(0, 12).map((w, i) => (
                    <div className="srow" key={i}>
                      <span>{w.environment}</span>
                      <span className="sname">{w.strategy_name}</span>
                      <span className="muted">{w.sample_count}</span>
                      <span className={cls(w.win_rate_3d)}>{fmt(w.win_rate_3d)}%</span>
                      <span className={w.weight >= 1 ? 'up' : 'down'}>×{w.weight}</span>
                      <span>
                        <span className={`evo-status evo-${w.status}`}>{w.status}</span>
                      </span>
                    </div>
                  ))}
                </div>
              </>
            )}
            {/* 进化轮次 */}
            {master.rounds.length > 0 && (
              <div className="hint muted mt-3">
                🔄 最近轮次：{master.rounds[0].note}
              </div>
            )}
          </>
        )}
        <div className="hint muted mt-2">
          🧬 进化机制：按"市场环境 × 策略"分组统计 3 日胜率与达标率（3日≥3%）——样本≥10 且胜率≥55%+达标率≥40% → <span className="evo-status evo-强化">强化</span>；胜率≥45% → 稳定；&lt;40% → 淘汰。高胜率组合将指导后续选股权重（持续自我进化）。
        </div>
      </div>
    </div>
  )
}

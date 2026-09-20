import { useEffect, useState } from 'react'
import { api, type TailItem, type TailResult } from '../api/client'
import { stripPrefix, useRealtimeQuotes } from '../hooks/useRealtimeQuotes'
import { SkeletonCard, SkeletonList } from './Skeleton'
import { EmptyState } from './EmptyState'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function TailRow({ r, idx, onPick, livePct }: { r: TailItem; idx: number; onPick: (code: string) => void; livePct?: number | null }) {
  const [open, setOpen] = useState(false)
  const pct = livePct ?? r.pct_chg
  return (
    <div className="morning-item" onClick={() => onPick(r.symbol)}>
      <div className="morning-rank">{idx + 1}</div>
      <div className="morning-main">
        <div className="morning-head">
          <span className="morning-name">{r.name}</span>
          <span className="morning-code muted">{r.symbol}</span>
          {r.is_value_latent && <span className="pump-tag value-latent-tag">价值潜伏</span>}
          {r.direction === 'buy' && <span className="pump-bad pump-tag">买入信号</span>}
          <span className="tail-conf">{r.confidence}置信</span>
        </div>
        <div className="morning-reasons">
          {(r.reasons || []).map((reason, i) => (
            <span className="morning-reason" key={i}>▸ {reason}</span>
          ))}
        </div>
        {r.entry && r.entry.length >= 2 && (
          <div className="tail-levels">
            参考买入 <span className="tail-entry">{fmt(r.entry[0])} ~ {fmt(r.entry[1])}</span>
            {r.stop != null && (
              <>
                {' '}· 止损 <span className="tail-stop">{fmt(r.stop)}</span>
              </>
            )}
          </div>
        )}
        {/* 上涨逻辑（可展开） */}
        {r.upside_reasons && r.upside_reasons.length > 0 && (
          <>
            <button
              className="mini-btn mt-2"
              onClick={(e) => {
                e.stopPropagation()
                setOpen(!open)
              }}
            >
              {open ? '收起布局逻辑' : '📈 布局逻辑（为什么能涨）'}
            </button>
            {open && (
              <div className="tail-upside" onClick={(e) => e.stopPropagation()}>
                {(r.upside_reasons || []).map((u, i) => (
                  <div className="tail-upside-item" key={i}>↑ {u}</div>
                ))}
              </div>
            )}
          </>
        )}
      </div>
      <div className="morning-score-wrap">
        <div className="morning-score">{fmt(r.composite_score)}</div>
        <div className={`morning-pct ${(pct ?? 0) >= 0 ? 'up' : 'down'}`}>
          {livePct != null ? '现价' : '盘'} {pct != null && pct > 0 ? '+' : ''}
          {fmt(pct)}%
        </div>
      </div>
    </div>
  )
}

export default function TailPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [result, setResult] = useState<TailResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  // 历史记录浏览
  const [viewDate, setViewDate] = useState('') // '' = 今日；非空 = 历史某日
  const [viewReport, setViewReport] = useState<TailResult | null>(null)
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
      .tailScreen(10, 70)
      .then((r) => !cancelled && setResult(r))
      .catch((e: unknown) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => !cancelled && setLoading(false))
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
      .tailScreen(10, 70, date)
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

  // 盘中 2s 实时滚动：入选股票现价跳动（覆盖 14:30 快照；历史视图不滚动）
  const rt = useRealtimeQuotes(!isHistory ? (active?.results.map((r) => r.symbol) ?? []) : [])

  const renderHeader = (
    <header className="stock-topbar">
      <button className="back-btn" onClick={onBack}>← 大盘</button>
      <div className="stock-title">
        <span className="stock-name">盘尾宝</span>
        <span className="stock-code">{isHistory ? `历史 · ${viewDate}` : '收盘前综合选股 · 每日 14:30 生成 · 当日结果锁定'}</span>
      </div>
      <div className="ml-auto flex gap-2 items-center">
        <span className="hz-badge hz-short_mid">短线/波段</span>
        <span className="status-pill">{isHistory ? '历史回看' : '尾盘综合'}</span>
      </div>
    </header>
  )

  const renderHistoryBar = (
    <div className="panel panel-spaced pad-10-14">
      <div className="history-bar">
        <span className="muted text-md">📜 历史盘尾宝</span>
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
      <div className="page pt-3">
        {renderHeader}
        {renderHistoryBar}
        <SkeletonCard rows={4} />
        <SkeletonCard rows={3} />
        <SkeletonList rows={4} />
      </div>
    )
  }

  if (isHistory && historyEmpty) {
    return (
      <div className="page pt-3">
        {renderHeader}
        {renderHistoryBar}
        <div className="panel mt-4">
          <EmptyState
            icon="📭"
            title={`盘尾宝 · ${viewDate}`}
            desc="该日期无盘尾宝数据（非交易日，或当日 14:30 服务未运行导致未生成）。每日 14:30 自动生成后落盘锁定，可随时回看。"
          />
        </div>
      </div>
    )
  }

  if (error && !loading) {
    return (
      <div className="page pt-3">
        {renderHeader}
        {renderHistoryBar}
        <div className="error-banner">⚠ {error}</div>
      </div>
    )
  }

  // 数据源故障态（status=data_source_error）：区别于"市场空手"，故障时不渲染
  // 扫描概览+结果列表，也不借用"宁可空仓"文案——这是临时故障，不是真实选股结论。
  if (active && active.status === 'data_source_error') {
    return (
      <div className="page">
        {renderHeader}
        {renderHistoryBar}
        <div className="panel panel-spaced tail-source-error">
          <h3 className="panel-title">今日综合选股 · {active.date}</h3>
          <div className="tail-error-box">
            <div className="tail-error-icon">📡</div>
            <div className="tail-error-main">
              <div className="tail-error-title">行情数据源暂时故障</div>
              <div className="tail-error-desc">
                今日 14:30 未能拉到全市场行情快照，盘尾宝暂未生成选股结果——这不是"今天没有好票"，而是数据源暂时没有接通。
              </div>
              <ul className="tail-error-list">
                <li>今日结果<b>不锁定</b>：网络恢复后，当日会自动重新生成并推送</li>
                <li>可点击下方"重试"重新拉取，或稍后刷新页面</li>
                <li>若持续故障，系统已自动告警，请留意推送通知</li>
              </ul>
            </div>
            <button className="mini-btn" onClick={() => loadToday()}>↻ 重试</button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="page">
      {renderHeader}
      {renderHistoryBar}

      {/* 非交易日提示 */}
      {active?.is_trade_day === false && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">盘尾宝 · {active.date}</h3>
          <p className="muted p-3">
            📅 今日非交易日（周末/节假日），不产生选股数据。下一交易日 14:30 自动生成并推送。
          </p>
        </div>
      )}

      {/* 未到生成时间提示 */}
      {active?.status === 'pending' && (
        <div className="panel panel-spaced">
          <h3 className="panel-title">盘尾宝 · {active.date}</h3>
          <p className="muted p-3">
            ⏰ 今日为交易日，但未到尾盘选股时间（{active.available_time || '14:30'}）——盘中数据不代表尾盘结论，不生成"今日"选股。请在 {active.available_time || '14:30'} 后刷新查看（14:30 自动生成并推送）。
          </p>
        </div>
      )}

      {/* 今日选股结果区（胜率统计 / 扫描概览 / 入选列表）—— 前置条件：当日选股**已生成**。
          `status='pending'`（未到尾盘选股时间）时当日尚无结论 ⇒ 整块不渲染，
          否则会与上方 `:245` 的「不生成"今日"选股」同屏互斥（把盘中 0 只读成当日结论）。
          与同页 `data_source_error`（early return、同样不渲染今日结论）取齐。 */}
      {active && !loading && active.status !== 'pending' && (
        <>
          {/* 胜率统计（验证选股能力） */}
          {active.stats && (
            <div className="panel panel-spaced">
              <h3 className="panel-title">历史胜率验证（近 30 日）</h3>
              {active.stats.samples === 0 ? (
                <p className="muted">暂无足够历史样本，运行数日后自动统计。</p>
              ) : (
                <>
                  <div className="bt-stats">
                    <div className="bt-stat">
                      <span className="bt-label">已回填样本</span>
                      <span className="bt-value">{active.stats.samples}</span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">次日胜率</span>
                      <span className={`bt-value ${(active.stats.win_1d ?? 0) >= 50 ? 'up' : 'down'}`}>
                        {fmt(active.stats.win_1d)}%
                      </span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">3日胜率</span>
                      <span className={`bt-value ${(active.stats.win_3d ?? 0) >= 50 ? 'up' : 'down'}`}>
                        {fmt(active.stats.win_3d)}%
                      </span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">5日胜率</span>
                      <span className={`bt-value ${(active.stats.win_5d ?? 0) >= 50 ? 'up' : 'down'}`}>
                        {fmt(active.stats.win_5d)}%
                      </span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">5日最大涨幅均值</span>
                      <span className="bt-value up">{fmt(active.stats.max_5d_avg)}%</span>
                    </div>
                  </div>
                  <div className="hint muted mt-2">
                    平均收益：次日 {fmt(active.stats.avg_1d)}% · 3日 {fmt(active.stats.avg_3d)}% · 5日 {fmt(active.stats.avg_5d)}%
                    {active.stats.by_score.length > 0 && (
                      <>
                        {' '}｜ 分档：{active.stats.by_score.map((b) => `${b.band} ${fmt(b.win_5d)}%胜率(${b.samples}只)`).join('，')}
                      </>
                    )}
                  </div>
                  {active.stats.monitor && active.stats.monitor.status !== 'insufficient' && (
                    <div className={`strategy-monitor ${active.stats.monitor.status}`}>
                      {active.stats.monitor.status === 'fail' ? '⚠ 策略近期走弱' : active.stats.monitor.status === 'decay' ? '△ 策略近期走弱' : '✓ 策略运行正常'}
                      ：{active.stats.monitor.note}
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {/* 仓位建议（凯利公式 + 情绪调节） */}
          {active.position && (
            <div className="panel panel-spaced">
              <h3 className="panel-title">仓位建议</h3>
              <div className="position-main">
                <span className={`position-pct ${active.position.position_pct >= 20 ? 'up' : active.position.position_pct <= 0 ? 'down' : 'flat'}`}>
                  {active.position.position_pct}%
                </span>
                <span className="position-suggestion">{active.position.suggestion}</span>
              </div>
              <div className="position-notes">
                <div className="position-note">📐 {active.position.method}</div>
                {active.position.emotion_note && <div className="position-note">🌊 {active.position.emotion_note}</div>}
                <div className="position-note">🛡 {active.position.max_loss_note}</div>
              </div>
            </div>
          )}

          {/* 赚钱效应闸门（选股前必看） */}
          {active.gate && (
            <div className="panel panel-spaced">
              <h3 className="panel-title">赚钱效应闸门</h3>
              <div className={`money-gate money-gate-${active.gate.gate}`}>
                <span className="money-gate-dot" />
                <div className="money-gate-main">
                  <span className="money-gate-label">{active.gate.label}</span>
                  <span className="money-gate-advice">{active.gate.advice}</span>
                </div>
              </div>
            </div>
          )}

          {/* 今日扫描概览 */}
          <div className="panel panel-spaced">
            <h3 className="panel-title">
              今日综合选股 · {active.date} {active.generated_at.slice(11, 19)}
            </h3>
            <div className="bt-stats">
              <div className="bt-stat">
                <span className="bt-label">扫描股票</span>
                <span className="bt-value">{active.scanned}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">初选候选</span>
                <span className="bt-value">{active.candidates ?? '--'}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">入选门槛</span>
                <span className="bt-value" style={{ color: 'var(--accent)' }}>{active.threshold} 分</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">综合入选</span>
                <span className={`bt-value ${active.results.length ? 'up' : 'flat'}`}>{active.results.length} 只</span>
              </div>
            </div>
            <div className="hint muted mt-3">
              综合维度：盘中资金 + 量价形态 + 六维信号（技术/资金/新闻/期货/市场/基本面）+ 趋势共振，严格门槛宁缺毋滥。
            </div>
          </div>

          {/* 结果列表 */}
          <div className="panel">
            <h3 className="panel-title">入选个股（{active.results.length}）</h3>
            {active.results.length === 0 ? (
              <p className="muted">
                今日无符合高门槛的个股 —— 宁可空仓，不勉强入场。可降低门槛后重试。
              </p>
            ) : (
              <div className="morning-list">
                {active.results.map((r, idx) => (
                  <TailRow key={r.symbol} r={r} idx={idx} onPick={onPick} livePct={rt[stripPrefix(r.symbol)]?.pct_chg} />
                ))}
              </div>
            )}
            <div className="hint muted mt-3">
              📌 尾盘宝：当日 14:30 选出的结果**当天锁定**，不随数据变化重新选股（保证尾盘选股胜率判定确定性）。现价/涨跌随盘中实时滚动仅供参考。⚠ 不构成投资建议。每日结果自动记录并统计胜率验证选股能力。
            </div>
          </div>
        </>
      )}
    </div>
  )
}


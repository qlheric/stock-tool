import { useCallback, useEffect, useState } from 'react'
import {
  api,
  type ConceptsData,
  type LadderData,
  type LhbData,
  type LhbStatsData,
  type NorthData,
  type ZtPoolsData,
} from '../api/client'
import ThsHotPanel from './ThsHotPanel'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

/** 元 → 亿元 */
function yi(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  const abs = Math.abs(v)
  return `${v < 0 ? '-' : ''}${(abs / 1e8).toFixed(2)}亿`
}

type Tab = 'lhb' | 'concepts' | 'north' | 'ztpool' | 'ladder'

/* ---------------- 龙虎榜 ---------------- */

function LhbTab({ onPick }: { onPick: (code: string) => void }) {
  const [data, setData] = useState<LhbData | null>(null)
  const [stats, setStats] = useState<LhbStatsData | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [d, s] = await Promise.all([api.marketLhb(5), api.marketLhbStats(60)])
      setData(d)
      setStats(s)
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const statLabels: [string, string][] = [
    ['overall', '全部上榜'],
    ['net_buy', '净买入'],
    ['net_sell', '净卖出'],
    ['institution', '机构参与'],
  ]

  if (!data) {
    return (
      <>
        {error && <div className="error-banner">⚠ {error}</div>}
        <div className="loading"><div className="loader" /></div>
      </>
    )
  }

  const isEmpty = data.stocks.length === 0 && data.institutions.length === 0 && data.seats.length === 0
  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 上榜后胜率（回测统计） */}
      {stats && stats.stats.overall && (
        <div className="panel panel-spaced">
          <div className="panel-title-row">
            <h3 className="panel-title">上榜后胜率（近 {stats.days} 日回测）</h3>
            <span className="risk-note m-0">基于东财"上榜后1/5日涨跌幅"字段</span>
          </div>
          <div className="bt-stats">
            {statLabels.map(([k, label]) => {
              const b = stats.stats[k as keyof typeof stats.stats]
              if (!b) return null
              return (
                <div className="bt-stat" key={k}>
                  <span className="bt-label">{label}（{b.samples} 样本）</span>
                  <span className={`bt-value ${cls(b.avg_1d)}`}>
                    1日 {b.avg_1d > 0 ? '+' : ''}{fmt(b.avg_1d)}% · 胜 {fmt(b.win_1d, 1)}%
                  </span>
                  <span className="muted text-sm">
                    5日 {b.avg_5d != null && b.avg_5d > 0 ? '+' : ''}{b.avg_5d != null ? fmt(b.avg_5d) : '--'}% · 胜 {b.win_5d != null ? fmt(b.win_5d, 1) : '--'}% · 5日样本 {b.n_5d != null ? b.n_5d : '--'}
                  </span>
                </div>
              )
            })}
          </div>
          <p className="risk-note mb-0">样本为近 60 日内上榜个股；机构净买榜详见下方。数据仅供研究，不构成建议。</p>
        </div>
      )}

      <div className="panel panel-spaced">
        <div className="panel-title-row">
          <h3 className="panel-title">上榜日期 {data.trade_dates.length > 0 ? data.trade_dates.join(' · ') : '（近5日无数据）'}</h3>
          <span className="muted text-base">数据源：东财龙虎榜</span>
        </div>
        {isEmpty && <p className="muted">近 5 日暂无龙虎榜数据（数据回补后展示，每日 16:20 自动采集）。</p>}
      </div>

      <div className="ms-grid">
        {/* 个股净买榜 */}
        <div className="panel">
          <h3 className="panel-title">龙虎榜个股 · 净买额</h3>
          <div className="screener-table">
            <div className="srow thead gcol-90-70-1fr-90">
              <span>名称</span>
              <span>涨跌</span>
              <span>解读/原因</span>
              <span>净买额</span>
            </div>
            {data.stocks.slice(0, 15).map((s) => (
              <div className="srow gcol-90-70-1fr-90" key={`${s.symbol}-${s.trade_date}`}>
                <span className="sname clickable" onClick={() => onPick(s.symbol)}>
                  {s.name}<span className="muted text-xs"> {s.symbol}</span>
                </span>
                <span className={cls(s.pct_chg)}>{s.pct_chg != null && s.pct_chg > 0 ? '+' : ''}{fmt(s.pct_chg)}%</span>
                <span className="muted text-sm ws-normal" title={s.reasons.join('；')}>
                  {s.interpret || s.reasons.join('、')}
                </span>
                <span className={cls(s.lhb_net)}>{s.lhb_net > 0 ? '+' : ''}{yi(s.lhb_net)}</span>
              </div>
            ))}
            {data.stocks.length === 0 && <p className="muted p-2">暂无数据</p>}
          </div>
        </div>

        {/* 机构净买榜 */}
        <div className="panel">
          <h3 className="panel-title">机构买卖 · 净买额</h3>
          <div className="screener-table">
            <div className="srow thead gcol-90-60-1fr-80">
              <span>名称</span>
              <span>机构</span>
              <span>上榜原因</span>
              <span>机构净买</span>
            </div>
            {data.institutions.slice(0, 15).map((s, i) => (
              <div className="srow gcol-90-60-1fr-80" key={`j${i}-${s.symbol}-${s.reason}`}>
                <span className="sname clickable" onClick={() => onPick(s.symbol)}>
                  {s.name}<span className="muted text-xs"> {s.symbol}</span>
                </span>
                <span className="muted text-sm">
                  {s.jg_buy_count != null && s.jg_buy_count > 0 ? `买${s.jg_buy_count}` : ''}
                  {s.jg_sell_count != null && s.jg_sell_count > 0 ? `卖${s.jg_sell_count}` : ''}
                </span>
                <span className="muted text-sm ws-normal">{s.reason}</span>
                <span className={cls(s.jg_net)}>{s.jg_net != null && s.jg_net > 0 ? '+' : ''}{yi(s.jg_net)}</span>
              </div>
            ))}
            {data.institutions.length === 0 && <p className="muted p-2">暂无数据</p>}
          </div>
        </div>
      </div>

      {/* 活跃席位 */}
      <div className="panel mt-4">
        <div className="panel-title-row">
          <h3 className="panel-title">活跃游资席位 · 总买卖净额</h3>
          {data.seat_disclaimer && <span className="risk-note m-0">{data.seat_disclaimer}</span>}
        </div>
        <div className="screener-table">
          <div className="srow thead gcol-1fr-70-70-1fr-100">
            <span>营业部</span>
            <span>买股数</span>
            <span>卖股数</span>
            <span>买入股票</span>
            <span>净额</span>
          </div>
          {data.seats.slice(0, 15).map((s, i) => (
            <div className="srow gcol-1fr-70-70-1fr-100" key={`s${i}-${s.seat_name}-${s.trade_date}`}>
              <span className="sname">
                {s.seat_name}
                {s.youzi.length > 0 && (
                  <>
                    {' '}
                    {s.youzi.map((nick, j) => (
                      <span key={nick} className={`ladder-chip ${s.youzi_premium[j] === 'negative' ? 'neg' : 'pos'}`} style={{ fontSize: 10, padding: '0 7px', cursor: 'default' }} title={s.youzi_style[j]}>
                        {nick}{s.youzi_premium[j] === 'positive' || s.youzi_premium[j] === 'next_day_70' || s.youzi_premium[j] === 'next_day_57' ? '↑' : s.youzi_premium[j] === 'negative' ? '⚠' : ''}
                      </span>
                    ))}
                  </>
                )}
              </span>
              <span className="up">{s.buy_count ?? '--'}</span>
              <span className="down">{s.sell_count ?? '--'}</span>
              <span className="muted text-sm ws-normal">{s.stocks}</span>
              <span className={cls(s.net_amount)}>{s.net_amount != null && s.net_amount > 0 ? '+' : ''}{yi(s.net_amount)}</span>
            </div>
          ))}
          {data.seats.length === 0 && <p className="muted p-2">暂无数据</p>}
        </div>
      </div>
    </>
  )
}

/* ---------------- 概念题材热度 ---------------- */

function ConceptsTab() {
  const [data, setData] = useState<ConceptsData | null>(null)
  const [error, setError] = useState('')

  // 「无东财成分口径」清单：concept_board 部分板块残留同花顺 T 码（桥解不出），
  // /concept/members 对这些板块恒为 0 行（DSH 2026-09-29 裁定：码空间=东财 BK，残留登记不硬凑）。
  // 数据文件 public/concept-no-em-caliber.json（241 名=C2+C3；C1 待 DSH 审核，届时替换文件即可）。
  const [noEm, setNoEm] = useState<Set<string> | null>(null)
  useEffect(() => {
    let alive = true
    fetch('/concept-no-em-caliber.json')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error('http ' + r.status))))
      .then((arr: unknown) => {
        if (!alive || !Array.isArray(arr)) return
        const s = new Set<string>()
        arr.forEach((n) => {
          if (typeof n !== 'string' || !n.trim()) return
          s.add(n.trim())
        })
        setNoEm(s)
      })
      .catch(() => {}) // 静默：清单缺失只少标注，不影响主功能；不渲染错误态
    return () => {
      alive = false
    }
  }, [])
  const noEmHit = (name: string): boolean => {
    if (!noEm || !name) return false
    if (noEm.has(name)) return true
    if (name.endsWith('概念') && name.length > 2 && noEm.has(name.slice(0, -2))) return true
    if (!name.endsWith('概念') && noEm.has(name + '概念')) return true
    return false
  }
  const NoEmBadge = ({ name }: { name: string }) =>
    noEmHit(name) ? (
      <span className="risk-note" style={{ marginLeft: 6 }} title="该板块在同花顺侧行情/涨跌仍有效；成分股映射需东财 BK 码，当前无对应（口径缺口，非故障）">
        无东财成分口径
      </span>
    ) : null

  const load = useCallback(async () => {
    try {
      setData(await api.marketConcepts())
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}
      {!data ? (
        <div className="loading"><div className="loader" /></div>
      ) : (
        <>
          <div className="ms-grid">
            <div className="panel">
              <div className="panel-title-row">
                <h3 className="panel-title">概念热度榜（当日涨跌）</h3>
                {data.concept_count > 0 && <span className="muted text-base">已覆盖 {data.concept_count} 个概念</span>}
              </div>
              <div className="screener-table">
                <div className="srow thead gcol-40-1fr-70-70-70">
                  <span>#</span>
                  <span>概念</span>
                  <span>当日</span>
                  <span>5日</span>
                  <span>20日</span>
                </div>
                {data.heat_top.map((h, i) => (
                  <div className="srow gcol-40-1fr-70-70-70" key={h.concept_code}>
                    <span className="muted">{i + 1}</span>
                    <span className="sname">
                      {h.concept_name}
                      <NoEmBadge name={h.concept_name} />
                    </span>
                    <span className={cls(h.pct_chg)}>{h.pct_chg > 0 ? '+' : ''}{fmt(h.pct_chg)}%</span>
                    <span className={cls(h.pct_5d)}>{h.pct_5d != null && h.pct_5d > 0 ? '+' : ''}{fmt(h.pct_5d)}%</span>
                    <span className={cls(h.pct_20d)}>{h.pct_20d != null && h.pct_20d > 0 ? '+' : ''}{fmt(h.pct_20d)}%</span>
                  </div>
                ))}
                {data.heat_top.length === 0 && <p className="muted p-2">暂无数据（概念指数回补后展示）</p>}
              </div>
              {data.heat_bottom.length > 0 && (
                <>
                  <h4 className="ms-sub-title">跌幅靠前</h4>
                  {data.heat_bottom.map((h) => (
                    <div className="srow gcol-40-1fr-70" key={`b${h.concept_code}`}>
                      <span className="muted">↓</span>
                      <span className="sname">
                        {h.concept_name}
                        <NoEmBadge name={h.concept_name} />
                      </span>
                      <span className={cls(h.pct_chg)}>{h.pct_chg > 0 ? '+' : ''}{fmt(h.pct_chg)}%</span>
                    </div>
                  ))}
                </>
              )}
            </div>

            <div className="panel">
              <h3 className="panel-title">概念驱动事件（同花顺概览）</h3>
              <div className="screener-table">
                {data.events.slice(0, 15).map((e, i) => (
                  <div className="srow gcol-1fr items-start" key={`e${i}`}>
                    <span>
                      <span className="sname">
                        {e.concept_name}
                        <NoEmBadge name={e.concept_name} />
                      </span>
                      {e.leader && e.leader !== '--' && <span className="muted"> · 龙头 {e.leader}</span>}
                      {e.member_count != null && <span className="muted"> · {e.member_count} 成分</span>}
                      <span className="muted"> · {e.event_date}</span>
                    </span>
                    <span className="muted text-sm ws-normal">{e.event}</span>
                  </div>
                ))}
                {data.events.length === 0 && <p className="muted p-2">暂无驱动事件</p>}
              </div>
            </div>
          </div>

          <div className="mt-4">
            <ThsHotPanel />
          </div>
        </>
      )}
    </>
  )
}

/* ---------------- 北向资金 ---------------- */

function NorthTab() {
  const [data, setData] = useState<NorthData | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setData(await api.marketNorth(60))
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const s = data?.stats
  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}
      {!data ? (
        <div className="loading"><div className="loader" /></div>
      ) : (
        <>
          <div className="panel panel-spaced">
            <h3 className="panel-title">北向资金（沪深股通）</h3>
            <div className="bt-stats">
              <div className="bt-stat">
                <span className="bt-label">当日成交净买额</span>
                <span className={`bt-value ${cls(s?.latest?.net_buy)}`}>
                  {s?.latest?.net_buy != null && s.latest.net_buy > 0 ? '+' : ''}{fmt(s?.latest?.net_buy)}亿
                </span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">近5日合计</span>
                <span className={`bt-value ${cls(s?.sum_5d)}`}>{s?.sum_5d != null && s.sum_5d > 0 ? '+' : ''}{fmt(s?.sum_5d)}亿</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">近20日合计</span>
                <span className={`bt-value ${cls(s?.sum_20d)}`}>{s?.sum_20d != null && s.sum_20d > 0 ? '+' : ''}{fmt(s?.sum_20d)}亿</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">历史累计净买额</span>
                <span className="bt-value">{fmt(s?.cum_net, 0)}亿</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">持股市值</span>
                <span className="bt-value">{s?.hold_mv != null ? `${fmt(s.hold_mv, 0)}亿` : '--'}</span>
              </div>
            </div>
            <p className="risk-note mb-0">⚠ {data.note}</p>
          </div>

          <div className="panel">
            <h3 className="panel-title">北向资金近期序列</h3>
            <div className="screener-table">
              <div className="srow thead gcol-110-90-100-100-1fr-80">
                <span>日期</span>
                <span>净买(亿)</span>
                <span>累计(亿)</span>
                <span>持股市值(亿)</span>
                <span>领涨股</span>
                <span>{s?.latest?.idx_name || '指数'}</span>
              </div>
              {data.series.slice(-15).reverse().map((r) => (
                <div className="srow gcol-110-90-100-100-1fr-80" key={r.trade_date}>
                  <span className="muted">{r.trade_date}</span>
                  <span className={cls(r.net_buy)}>{r.net_buy != null && r.net_buy > 0 ? '+' : ''}{fmt(r.net_buy)}</span>
                  <span>{fmt(r.cum_net, 0)}</span>
                  <span>{r.hold_mv != null ? fmt(r.hold_mv, 0) : '--'}</span>
                  <span className="muted text-base">
                    {r.leader_name}{r.leader_pct != null && r.leader_pct > 0 ? ` +${fmt(r.leader_pct)}%` : ''}
                  </span>
                  <span className={cls(r.idx_pct)}>{r.idx_pct != null && r.idx_pct > 0 ? '+' : ''}{fmt(r.idx_pct)}%</span>
                </div>
              ))}
              {data.series.length === 0 && <p className="muted p-2">暂无数据</p>}
            </div>
          </div>
        </>
      )}
    </>
  )
}

/* ---------------- 涨停池 ---------------- */

function ZtPoolTab({ onPick }: { onPick: (code: string) => void }) {
  const [data, setData] = useState<ZtPoolsData | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setData(await api.marketZtPools())
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const s = data?.sentiment
  const zt = data?.zt ?? []
  const zb = data?.zb ?? []
  const dt = data?.dt ?? []
  const ladderEntries = s?.ladder ? Object.entries(s.ladder) : []

  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}
      {!data ? (
        <div className="loading"><div className="loader" /></div>
      ) : data.error ? (
        <div className="panel"><p className="muted">{data.error}</p></div>
      ) : (
        <>
          {/* 情绪速算卡 */}
          {s && (
            <div className="panel panel-spaced">
              <div className="panel-title-row">
                <h3 className="panel-title">涨停情绪速算 · {data.trade_date || '--'}</h3>
              </div>
              <div className="bt-stats">
                <div className="bt-stat">
                  <span className="bt-label">涨停 / 炸板 / 跌停</span>
                  <span className="bt-value">
                    <span className="up">{s.zt_count}</span> / <span className="flat">{s.zb_count}</span> / <span className="down">{s.dt_count}</span>
                  </span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">炸板率</span>
                  <span className="bt-value">{fmt(s.break_rate, 1)}%</span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">最高板</span>
                  <span className="bt-value">{s.max_height} 板</span>
                </div>
                <div className="bt-stat">
                  <span className="bt-label">晋级率</span>
                  <span className="bt-value">{s.promote_rate != null ? `${fmt(s.promote_rate, 1)}%` : '--'}</span>
                </div>
              </div>
              {ladderEntries.length > 0 && (
                <div className="mt-3 flex gap-2 flex-wrap">
                  {ladderEntries.map(([n, c]) => (
                    <span key={n} className="ladder-chip base" style={{ cursor: 'default' }}>
                      {n}板<em>×{c}</em>
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="ms-grid">
            {/* 涨停池 */}
            <div className="panel">
              <h3 className="panel-title">涨停池</h3>
              <div className="screener-table">
                <div className="srow thead gcol-110-60-50-70-60-70-1fr">
                  <span>名称</span>
                  <span>涨跌</span>
                  <span>板数</span>
                  <span>封板时间</span>
                  <span>炸板次数</span>
                  <span>板型</span>
                  <span>题材</span>
                </div>
                {zt.map((z) => (
                  <div className="srow gcol-110-60-50-70-60-70-1fr" key={z.symbol}>
                    <span className="sname clickable" onClick={() => onPick(z.symbol)}>
                      {z.name}<span className="muted text-xs"> {z.symbol}</span>
                    </span>
                    <span className={cls(z.pct)}>{z.pct != null && z.pct > 0 ? '+' : ''}{fmt(z.pct)}%</span>
                    <span className="up">{z.limit_days}板</span>
                    <span className="muted text-sm">{z.first_seal || '--'}</span>
                    <span className={z.break_times != null && z.break_times > 0 ? 'down' : 'muted'} style={{ fontSize: 11 }}>
                      {z.break_times != null && z.break_times > 0 ? z.break_times : '--'}
                    </span>
                    <span className="muted text-sm">{z.board_type || '--'}</span>
                    <span className="muted text-sm ws-normal">{z.reason || '--'}</span>
                  </div>
                ))}
                {zt.length === 0 && <p className="muted p-2">暂无数据</p>}
              </div>
            </div>

            {/* 炸板池 */}
            <div className="panel">
              <h3 className="panel-title">炸板池</h3>
              <div className="screener-table">
                <div className="srow thead gcol-110-60-70-70-1fr">
                  <span>名称</span>
                  <span>涨跌</span>
                  <span>炸板次数</span>
                  <span>振幅</span>
                  <span>行业</span>
                </div>
                {zb.map((z) => (
                  <div className="srow gcol-110-60-70-70-1fr" key={z.symbol}>
                    <span className="sname">{z.name}<span className="muted text-xs"> {z.symbol}</span></span>
                    <span className={cls(z.pct)}>{z.pct != null && z.pct > 0 ? '+' : ''}{fmt(z.pct)}%</span>
                    <span className={z.break_times != null && z.break_times > 0 ? 'down' : 'muted'} style={{ fontSize: 11 }}>{z.break_times ?? '--'}</span>
                    <span className={cls(z.amplitude)}>{z.amplitude != null ? `${fmt(z.amplitude)}%` : '--'}</span>
                    <span className="muted text-sm ws-normal">{z.industry || '--'}</span>
                  </div>
                ))}
                {zb.length === 0 && <p className="muted p-2">暂无数据</p>}
              </div>
            </div>
          </div>

          {/* 跌停池 */}
          <div className="panel mt-4">
            <h3 className="panel-title">跌停池</h3>
            <div className="screener-table">
              <div className="srow thead gcol-110-60-70-70-1fr">
                <span>名称</span>
                <span>涨跌</span>
                <span>连续跌停</span>
                <span>开板次数</span>
                <span>行业</span>
              </div>
              {dt.map((z) => (
                <div className="srow gcol-110-60-70-70-1fr" key={z.symbol}>
                  <span className="sname">{z.name}<span className="muted text-xs"> {z.symbol}</span></span>
                  <span className={cls(z.pct)}>{z.pct != null && z.pct > 0 ? '+' : ''}{fmt(z.pct)}%</span>
                  <span className="down">{z.dt_days != null ? `${z.dt_days}板` : '--'}</span>
                  <span className={z.open_times != null && z.open_times > 0 ? 'up' : 'muted'} style={{ fontSize: 11 }}>{z.open_times ?? '--'}</span>
                  <span className="muted text-sm ws-normal">{z.industry || '--'}</span>
                </div>
              ))}
              {dt.length === 0 && <p className="muted p-2">暂无数据</p>}
            </div>
          </div>
        </>
      )}
    </>
  )
}

/* ---------------- 连板梯队 ---------------- */

function LadderTab({ onPick }: { onPick: (code: string) => void }) {
  const [data, setData] = useState<LadderData | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setData(await api.marketLadder())
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const heightLabel = (h: number) => (h >= 3 ? `${h} 板 · 高度板` : h === 2 ? '2 板 · 晋级' : '1 板 · 首板')

  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}
      {!data ? (
        <div className="loading"><div className="loader" /></div>
      ) : data.error || !data.tiers || !data.stats ? (
        <div className="panel"><p className="muted">暂无 K 线数据，无法计算连板梯队。</p></div>
      ) : (
        <>
          <div className="panel panel-spaced">
            <div className="panel-title-row">
              <h3 className="panel-title">连板梯队 · {data.trade_date}</h3>
              <span className="muted text-base">
                {data.source === 'kline_fallback' ? 'K线识别兜底（官方池无数据）' : '东财官方涨停池 + 同花顺涨停揭秘'}
              </span>
            </div>
            <div className="bt-stats">
              <div className="bt-stat">
                <span className="bt-label">涨停 / 跌停</span>
                <span className="bt-value"><span className="up">{data.stats.limit_up_count}</span> / <span className="down">{data.stats.dt_count ?? '--'}</span></span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">炸板 / 炸板率</span>
                <span className="bt-value">{data.stats.zb_count ?? '--'} / {data.stats.break_rate != null ? `${fmt(data.stats.break_rate, 1)}%` : '--'}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">最高板</span>
                <span className="bt-value">{data.stats.max_height} 板</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">晋级率（昨涨停→今涨停）</span>
                <span className="bt-value">{data.stats.promote_rate != null ? `${fmt(data.stats.promote_rate, 1)}%` : '--'}</span>
              </div>
            </div>
            {data.stats.tier_promotion && Object.keys(data.stats.tier_promotion).length > 0 && (
              <div className="mt-2 flex gap-2 flex-wrap">
                {Object.entries(data.stats.tier_promotion).map(([n, v]) => (
                  <span key={n} className="strategy-monitor normal mt-0">
                    {n}板晋级：{v.promoted}/{v.base}（{fmt(v.rate, 0)}%）
                  </span>
                ))}
              </div>
            )}
            <p className="risk-note mb-0">
              梯队高度 = 市场做多信心：高度板断档 → 情绪退潮信号；高度持续抬升 → 高潮可积极。炸板率 &gt;30% 警惕分歧。
            </p>
          </div>

          {data.tiers.length === 0 ? (
            <div className="panel"><p className="muted">今日无涨停（情绪冰点信号）。</p></div>
          ) : (
            data.tiers.map((t) => (
              <div className="panel ladder-tier mb-3" key={t.height}>
                <div className="panel-title-row">
                  <h3 className="panel-title">{heightLabel(t.height)}</h3>
                  <span className="muted text-base">{t.count} 只</span>
                </div>
                <div className="ladder-chips">
                  {t.stocks.map((s) => (
                    <span
                      key={s.symbol}
                      className={`ladder-chip ${t.height >= 3 ? 'high' : t.height === 2 ? 'mid' : 'base'}`}
                      onClick={() => onPick(s.symbol)}
                      title={[
                        `${s.name} ${s.symbol}`,
                        s.board,
                        s.board_type && `板型:${s.board_type}`,
                        s.first_seal && `首封:${s.first_seal}`,
                        s.break_times != null && s.break_times > 0 ? `炸板${s.break_times}次` : '',
                        s.seal_rate != null ? `封板率${Math.round(s.seal_rate * 100)}%` : '',
                        s.reason,
                      ].filter(Boolean).join(' · ')}
                    >
                      {s.name}
                      {s.board && <em>{s.board}</em>}
                      {s.board_type === '一字板' && <em className="zt-yi">一字</em>}
                      {s.break_times != null && s.break_times > 0 && <em className="zt-zb">炸{s.break_times}</em>}
                    </span>
                  ))}
                </div>
              </div>
            ))
          )}
        </>
      )}
    </>
  )
}

/* ---------------- 页面外壳 ---------------- */

export default function MarketStructPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [tab, setTab] = useState<Tab>('lhb')

  const tabs: [Tab, string][] = [
    ['lhb', '龙虎榜'],
    ['concepts', '概念热度'],
    ['north', '北向资金'],
    ['ztpool', '涨停池'],
    ['ladder', '连板梯队'],
  ]

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">市场结构</span>
          <span className="stock-code">P1 · 认知市场：龙虎榜 / 概念 / 北向 / 连板 → 决定什么时候重仓</span>
        </div>
      </header>

      <div className="cat-tabs mb-4">
        {tabs.map(([k, label]) => (
          <button key={k} className={`cat-tab ${tab === k ? 'active' : ''}`} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </div>

      {tab === 'lhb' && <LhbTab onPick={onPick} />}
      {tab === 'concepts' && <ConceptsTab />}
      {tab === 'north' && <NorthTab />}
      {tab === 'ztpool' && <ZtPoolTab onPick={onPick} />}
      {tab === 'ladder' && <LadderTab onPick={onPick} />}
    </div>
  )
}

import { useCallback, useEffect, useState } from 'react'
import { api, type StockAnalysis, type TrendPeriod } from '../api/client'
import KlineChart from './KlineChart'
import SignalCardPanel from './SignalCard'
function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

/** 趋势状态配色 */
function stateCls(state: string): string {
  if (state === '上升') return 'up'
  if (state === '下降') return 'down'
  return 'flat'
}

function PeriodChip({ label, p }: { label: string; p: TrendPeriod }) {
  return (
    <div className="period-chip">
      <span className="period-label">{label}</span>
      <span className={`period-state ${stateCls(p.state)}`}>{p.state}</span>
      <span className="period-strength">强度 {fmt(p.strength, 1)}</span>
    </div>
  )
}

/** 多周期趋势卡片 */
function TrendCard({ analysis }: { analysis: StockAnalysis }) {
  const t = analysis.trend
  if (!t) return null
  const res = t.resonance
  return (
    <div className="panel trend-card">
      <div className="trend-left">
        <h3 className="panel-title">多周期趋势</h3>
        <div className="period-row">
          <PeriodChip label="日线" p={t.daily} />
          <PeriodChip label="周线" p={t.weekly} />
          <PeriodChip label="月线" p={t.monthly} />
        </div>
      </div>
      <div className="trend-right">
        <div className={`resonance-label ${res.label.includes('下降') || res.label === '空头趋势' ? 'down' : ''}`}>
          {res.label}
        </div>
        <div className="resonance-stars">{'★'.repeat(res.level)}{'☆'.repeat(5 - res.level)}</div>
        <div className="resonance-desc muted">{res.desc}</div>
      </div>
    </div>
  )
}

/** 最新指标汇总卡片 */
function IndicatorSummary({ analysis }: { analysis: StockAnalysis }) {
  const last = analysis.indicators[analysis.indicators.length - 1]
  if (!last) return null
  const kdjDiff =
    typeof last.kdj_k === 'number' && typeof last.kdj_d === 'number' ? last.kdj_k - last.kdj_d : 0
  const items: [string, string, string][] = [
    ['MA5 / MA20', `${fmt(last.ma5)} / ${fmt(last.ma20)}`, cls(last.ma5 && last.ma20 ? last.ma5 - last.ma20 : 0)],
    ['MACD', `${fmt(last.macd_dif, 3)} / ${fmt(last.macd_dea, 3)}`, cls(last.macd)],
    ['KDJ', `${fmt(last.kdj_k)} / ${fmt(last.kdj_d)} / ${fmt(last.kdj_j)}`, cls(kdjDiff)],
    ['RSI(6/14)', `${fmt(last.rsi6)} / ${fmt(last.rsi14)}`, 'flat'],
    ['BOLL', `${fmt(last.boll_upper)} / ${fmt(last.boll_lower)}`, 'flat'],
    ['ATR', fmt(last.atr), 'flat'],
    ['量比', fmt(last.vol_ratio), 'flat'],
  ]
  return (
    <div className="ind-summary">
      <div className="ind-grid">
        {items.map(([label, value, c]) => (
          <div className="ind-cell" key={label}>
            <span className="ind-label">{label}</span>
            <span className={`ind-value ${c}`}>{value}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

export default function StockPage({ code, onBack }: { code: string; onBack: () => void }) {
  const [analysis, setAnalysis] = useState<StockAnalysis | null>(null)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [loading, setLoading] = useState(true)
  // 盘中 2s 实时滚动：行情头覆盖值（close / pct_chg / time）
  const [rtQuote, setRtQuote] = useState<{ close: number | null; pct_chg: number | null; time: string } | null>(null)

  const load = useCallback(async (c: string) => {
    setLoading(true)
    setError('')
    try {
      const data = await api.analysis(c)
      setAnalysis(data)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load(code)
    // 盘中实时滚动：交易日 9:30-15:00 每 15s 全量刷新；盘外 60s
    let tick = 0
    const timer = setInterval(() => {
      const now = new Date()
      const day = now.getDay()
      const t = now.getHours() * 60 + now.getMinutes()
      const trading = day >= 1 && day <= 5 && t >= 570 && t <= 900
      tick++
      if (trading || tick % 4 === 0) load(code)
    }, 15000)
    // 盘中 2s 轻量滚动：腾讯 qt 实时报价覆盖行情头
    const rtTimer = setInterval(async () => {
      const now = new Date()
      const day = now.getDay()
      const t = now.getHours() * 60 + now.getMinutes()
      if (!(day >= 1 && day <= 5 && t >= 570 && t <= 900)) return
      try {
        const data = await api.realtimeQuotes(code)
        const q = data.quotes[0]
        if (q) setRtQuote({ close: q.close, pct_chg: q.pct_chg, time: q.time })
      } catch {
        /* 静默：单次失败不打断滚动 */
      }
    }, 2000)
    return () => {
      clearInterval(timer)
      clearInterval(rtTimer)
    }
  }, [code, load])

  if (loading && !analysis) {
    return (
      <div className="loading">
        <div className="loader" />
        <p>正在加载 {code} 数据…</p>
      </div>
    )
  }

  if (!analysis || !analysis.stock) {
    return (
      <div className="page">
        <button className="back-btn" onClick={onBack}>← 返回大盘</button>
        <div className="error-banner">⚠ {error || '未找到该股票'}</div>
      </div>
    )
  }

  return (
    <div className="page stock-page">
      {/* 行情头：股票名 + 板块 + 当日涨跌报价 */}
      <div className="stock-header">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-header-info">
          <div className="stock-header-name-row">
            <span className="stock-name">{analysis.stock.name}</span>
            <span className="stock-code">{analysis.stock.symbol}</span>
            {analysis.stock.industry && <span className="stock-industry">{analysis.stock.industry}</span>}
          </div>
          <div className="stock-header-quote">
            <span className={`stock-quote-close ${cls(rtQuote?.pct_chg ?? analysis.stock.pct_chg)}`}>
              {fmt(rtQuote?.close ?? analysis.stock.close)}
            </span>
            <span className={`stock-quote-pct ${cls(rtQuote?.pct_chg ?? analysis.stock.pct_chg)}`}>
              {rtQuote?.pct_chg != null && rtQuote.pct_chg > 0 ? '+' : ''}
              {fmt(rtQuote?.pct_chg ?? analysis.stock.pct_chg)}%
            </span>
            <span className="stock-quote-label">今日 {rtQuote?.time || ''}</span>
          </div>
        </div>
        <div className="stock-header-actions">
          <button
            className="nav-btn"
            onClick={async () => {
              try {
                await api.addWatch(analysis.stock.ts_code)
                setMsg('已加入自选 ✓')
              } catch (e: unknown) {
                setMsg(e instanceof Error ? e.message : '操作失败')
              }
            }}
          >
            + 自选
          </button>
          <button
            className="nav-btn"
            onClick={async () => {
              try {
                await api.simOpen(analysis.stock.symbol)
                setMsg('已模拟买入 ✓')
              } catch (e: unknown) {
                setMsg(e instanceof Error ? e.message : '操作失败')
              }
            }}
          >
            模拟买入
          </button>
        </div>
      </div>

      {msg && <div className="error-banner" style={{ borderColor: 'rgba(125,255,176,0.4)', color: '#7dffb0' }}>{msg}</div>}

      {error && <div className="error-banner">⚠ {error}</div>}

      <TrendCard analysis={analysis} />

      {analysis.profit_effect && (
        <div className="panel profit-effect-panel">
          <h3 className="panel-title">赚钱效应</h3>
          <div className="pe-main">
            <span className={`pe-score ${(analysis.profit_effect.score) >= 55 ? 'up' : 'down'}`}>
              {fmt(analysis.profit_effect.score)}
            </span>
            <span className="pe-label">{analysis.profit_effect.label}</span>
          </div>
          <div className="pe-metrics">
            <div className="pe-cell">
              <span className="pe-k">5日涨幅</span>
              <span className={`pe-v ${cls(analysis.profit_effect.ret_5d)}`}>{analysis.profit_effect.ret_5d > 0 ? '+' : ''}{fmt(analysis.profit_effect.ret_5d)}%</span>
            </div>
            <div className="pe-cell">
              <span className="pe-k">20日涨幅</span>
              <span className={`pe-v ${cls(analysis.profit_effect.ret_20d)}`}>{analysis.profit_effect.ret_20d > 0 ? '+' : ''}{fmt(analysis.profit_effect.ret_20d)}%</span>
            </div>
            <div className="pe-cell">
              <span className="pe-k">上涨天数占比</span>
              <span className="pe-v">{fmt(analysis.profit_effect.up_ratio, 0)}%</span>
            </div>
            <div className="pe-cell">
              <span className="pe-k">20日新高</span>
              <span className="pe-v">{analysis.profit_effect.is_20d_high ? '✓ 突破' : '未突破'}</span>
            </div>
          </div>
          <div className="pe-reasons">
            {(analysis.profit_effect.reasons || []).map((r, i) => (
              <span className="pe-reason" key={i}>▸ {r}</span>
            ))}
          </div>
        </div>
      )}

      <SignalCardPanel code={code} />

      <IndicatorSummary analysis={analysis} />

      <div className="panel chart-panel">
        <KlineChart klines={analysis.klines} indicators={analysis.indicators} />
      </div>

      <div className="mid-row">
        <div className="panel">
          <h3 className="panel-title">最近大单 / 主力资金</h3>
          <div className="deal-list">
            {analysis.fund.length === 0 && <span className="muted">暂无资金数据</span>}
            {analysis.fund.slice(0, 8).map((d, i) => (
              <div className="deal-item" key={i}>
                <span className="muted">{d.trade_time.slice(5)}</span>
                <span>{d.deal_type || '大单'}</span>
                <span className={d.amount > 0 && (d.deal_type || '').includes('流入') ? 'up' : d.amount < 0 || (d.deal_type || '').includes('流出') ? 'down' : 'muted'}>
                  {fmt(d.amount / 1e4)}万
                </span>
              </div>
            ))}
          </div>
        </div>
        <div className="panel">
          <h3 className="panel-title">融资融券</h3>
          <div className="deal-list">
            {analysis.margin.length === 0 && <span className="muted">暂无融资融券数据（T+1）</span>}
            {analysis.margin.map((m) => (
              <div className="deal-item" key={m.trade_date}>
                <span className="muted">{m.trade_date.slice(5)}</span>
                <span>融资 {fmt(m.margin_balance / 1e8)}亿</span>
                <span>买入 {fmt(m.margin_buy / 1e8)}亿</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* 估值 + 财务 */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <h3 className="panel-title">估值与财务</h3>
        <div className="val-fin-grid">
          <div className="val-cell">
            <span className="val-label">PE(TTM)</span>
            <span className="val-num">{analysis.valuation?.pe_ttm ? fmt(analysis.valuation.pe_ttm.value) : '--'}</span>
            {analysis.valuation?.pe_ttm && <span className="val-date muted">{analysis.valuation.pe_ttm.trade_date}</span>}
          </div>
          <div className="val-cell">
            <span className="val-label">PB</span>
            <span className="val-num">{analysis.valuation?.pb ? fmt(analysis.valuation.pb.value) : '--'}</span>
          </div>
          {analysis.financial.length > 0 && (
            <>
              <div className="val-cell">
                <span className="val-label">EPS（{analysis.financial[0].report_date}）</span>
                <span className="val-num">{fmt(analysis.financial[0].eps)}</span>
              </div>
              <div className="val-cell">
                <span className="val-label">ROE</span>
                <span className="val-num">{fmt(analysis.financial[0].roe)}%</span>
              </div>
              <div className="val-cell">
                <span className="val-label">净利同比</span>
                <span className={`val-num ${cls(analysis.financial[0].profit_yoy)}`}>
                  {analysis.financial[0].profit_yoy && analysis.financial[0].profit_yoy > 0 ? '+' : ''}
                  {fmt(analysis.financial[0].profit_yoy)}%
                </span>
              </div>
              <div className="val-cell">
                <span className="val-label">毛利率</span>
                <span className="val-num">{fmt(analysis.financial[0].gross_margin)}%</span>
              </div>
              <div className="val-cell">
                <span className="val-label">资产负债率</span>
                <span className="val-num">{fmt(analysis.financial[0].debt_ratio)}%</span>
              </div>
            </>
          )}
          {analysis.financial.length === 0 && !analysis.valuation && (
            <span className="muted">暂无财务与估值数据（运行 fetch_enhance 采集）</span>
          )}
        </div>
      </div>

      {/* 新闻舆情 */}
      <div className="panel">
        <h3 className="panel-title">新闻舆情（{analysis.news.length}）</h3>
        {analysis.news.length === 0 && <span className="muted">暂无新闻数据</span>}
        <div className="news-list">
          {analysis.news.map((n, i) => (
            <div className="news-item" key={i}>
              <span className={`news-sent ${n.sentiment_label === '利好' ? 'up' : n.sentiment_label === '利空' ? 'down' : 'flat'}`}>
                {n.sentiment_label}
              </span>
              <span className="news-title">{n.title}</span>
              <span className="news-meta muted">
                {n.source} · {n.publish_time.slice(5, 16)}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

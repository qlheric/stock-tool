import { useCallback, useState } from 'react'
import { api, type StockCardData } from '../api/client'
import { useRealtimeQuotes } from '../hooks/useRealtimeQuotes'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h3 className="panel-title">{title}</h3>
      {children}
    </div>
  )
}

function KV({ k, v, vCls }: { k: string; v: string; vCls?: string }) {
  return (
    <div className="val-cell" style={{ minWidth: 0 }}>
      <span className="val-label">{k}</span>
      <span className={`val-num ${vCls || ''}`} style={{ fontSize: 15 }}>{v}</span>
    </div>
  )
}

export default function StockCardPage({ onBack }: { onBack: () => void }) {
  const [code, setCode] = useState('600519')
  const [card, setCard] = useState<StockCardData | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const query = useCallback(async (c: string) => {
    if (!c.trim()) return
    setLoading(true)
    setError('')
    try {
      const d = await api.stockCard(c.trim())
      setCard(d)
    } catch (e: unknown) {
      setCard(null)
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [])

  const riskCls = card?.risk
    ? card.risk.risk_level.includes('高') ? 'fail' : card.risk.risk_level.includes('中') ? 'decay' : 'normal'
    : ''

  // 盘中 2s 实时滚动：查询后行情卡现价跳动
  const rt = useRealtimeQuotes(card?.basic?.symbol ? [card.basic.symbol] : [])
  const liveQuote = (() => {
    if (!card?.quote) return null
    const key = card.basic?.symbol ?? code
    const live = rt[key.replace(/^[a-z]{2}/i, '')]
    return {
      close: live?.close ?? card.quote.close,
      pct_chg: live?.pct_chg ?? card.quote.pct_chg,
    }
  })()

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">个股速查卡</span>
          <span className="stock-code">P3 · 买前速查：基本面 / 财务风险 / 解禁 / 质押 / 龙虎榜 / 题材</span>
        </div>
      </header>

      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="add-row">
          <input
            value={code}
            onChange={(e) => setCode(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && query(code)}
            placeholder="输入6位代码，如 600519"
            className="add-input"
          />
          <button className="run-btn" style={{ padding: '9px 20px', fontSize: 13 }} onClick={() => query(code)} disabled={loading}>
            {loading ? '查询中…' : '查询'}
          </button>
        </div>
      </div>

      {error && <div className="error-banner">⚠ {error}</div>}
      {card?.error && <div className="error-banner">⚠ {card.error}</div>}

      {card && !card.error && (
        <>
          {/* 基本信息 */}
          <Card title={`${card.basic?.name || card.basic?.symbol || ''} · 基本信息`}>
            <div className="val-fin-grid">
              <KV k="代码" v={card.basic?.symbol || '--'} />
              <KV k="行业" v={card.board || card.basic?.industry || '--'} />
              <KV k="市场" v={card.basic?.market || '--'} />
              <KV k="上市日期" v={card.basic?.list_date || '--'} />
              <KV k="总股本(万股)" v={card.basic?.total_share != null ? fmt(card.basic.total_share, 0) : '--'} />
              <KV k="流通股本(万股)" v={card.basic?.float_share != null ? fmt(card.basic.float_share, 0) : '--'} />
            </div>
          </Card>

          {/* 行情 */}
          {card.quote && liveQuote && (
            <Card title="最新行情">
              <div className="ind-main">
                <span className={`ind-price ${cls(liveQuote.close)}`}>{fmt(liveQuote.close)}</span>
                <span className={`ind-pct ${cls(liveQuote.pct_chg)}`}>
                  {liveQuote.pct_chg != null && liveQuote.pct_chg > 0 ? '+' : ''}{fmt(liveQuote.pct_chg)}%
                </span>
                <span className="muted">{card.quote.trade_date}</span>
              </div>
            </Card>
          )}

          {/* 财务 + 估值 */}
          <Card title="财务与估值">
            <div className="val-fin-grid">
              <KV k="ROE" v={card.finance?.roe != null ? `${fmt(card.finance.roe)}%` : '--'} />
              <KV k="营收增速" v={card.finance?.revenue_yoy != null ? `${fmt(card.finance.revenue_yoy)}%` : '--'} vCls={cls(card.finance?.revenue_yoy)} />
              <KV k="净利增速" v={card.finance?.profit_yoy != null ? `${fmt(card.finance.profit_yoy)}%` : '--'} vCls={cls(card.finance?.profit_yoy)} />
              <KV k="毛利率" v={card.finance?.gross_margin != null ? `${fmt(card.finance.gross_margin)}%` : '--'} />
              <KV k="负债率" v={card.finance?.debt_ratio != null ? `${fmt(card.finance.debt_ratio)}%` : '--'} vCls={card.finance?.debt_ratio != null && card.finance.debt_ratio > 70 ? 'up' : ''} />
              <KV k="PE(TTM)" v={card.valuation?.pe_ttm != null ? fmt(card.valuation.pe_ttm) : '--'} />
              <KV k="PB" v={card.valuation?.pb != null ? fmt(card.valuation.pb) : '--'} />
            </div>
            {card.finance && <p className="muted" style={{ fontSize: 11, marginBottom: 0 }}>报告期：{card.finance.report_date}</p>}
          </Card>

          {/* 财务风险 */}
          {card.risk && (
            <Card title="财务暴雷风险">
              <span className={`strategy-monitor ${riskCls}`} style={{ marginTop: 0, marginBottom: 8 }}>{card.risk.risk_level} · 风险分 {card.risk.risk_score}</span>
              {card.risk.signals.length > 0 ? (
                <div className="screener-table">
                  {card.risk.signals.map((sg) => (
                    <div className="srow" key={sg.id} style={{ gridTemplateColumns: '90px 1fr' }}>
                      <span className="up">{sg.name}</span>
                      <span className="muted" style={{ fontSize: 11, whiteSpace: 'normal' }}>{sg.evidence}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="muted" style={{ margin: 0 }}>未命中风险信号</p>
              )}
            </Card>
          )}

          {/* 解禁 */}
          {card.unlock && card.unlock.length > 0 && (
            <Card title="未来 30 天解禁">
              <div className="screener-table">
                {card.unlock.map((u, i) => (
                  <div className="srow" key={`${u.free_date}-${i}`} style={{ gridTemplateColumns: '110px 70px 1fr' }}>
                    <span className="muted">{u.free_date}</span>
                    <span className={u.risk === '高冲击' ? 'up' : ''}>{fmt(u.ratio)}%</span>
                    <span className={`strategy-monitor ${u.risk === '高冲击' ? 'fail' : u.risk === '中冲击' ? 'decay' : 'normal'}`} style={{ marginTop: 0, padding: '1px 6px', textAlign: 'center' }}>{u.risk}</span>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* 质押 */}
          {card.pledge && card.pledge.pledge_ratio != null && (
            <Card title="股权质押">
              <div className="val-fin-grid">
                <KV k="质押比例" v={`${fmt(card.pledge.pledge_ratio)}%`} vCls={card.pledge.pledge_ratio >= 30 ? 'up' : ''} />
                <KV k="质押市值(万)" v={card.pledge.pledge_mv != null ? fmt(card.pledge.pledge_mv, 0) : '--'} />
                <KV k="质押笔数" v={card.pledge.pledge_count != null ? String(card.pledge.pledge_count) : '--'} />
              </div>
              {card.pledge.pledge_ratio >= 30 && <p className="strategy-monitor fail" style={{ marginTop: 8, marginBottom: 0 }}>⚠ 高质押：股价下跌易触发平仓线踩踏</p>}
            </Card>
          )}

          {/* 龙虎榜 + 题材 */}
          {(card.lhb || card.ths_reason) && (
            <Card title="资金与题材">
              {card.lhb && (
                <p className="muted" style={{ margin: '0 0 6px' }}>
                  近 30 天上榜 <span className="up">{card.lhb.times}</span> 次 · 净买额合计 <span className={cls(card.lhb.net)}>{card.lhb.net > 0 ? '+' : ''}{card.lhb.net >= 1e8 ? `${fmt(card.lhb.net / 1e8)}亿` : `${fmt(card.lhb.net / 1e4)}万`}</span>
                </p>
              )}
              {card.ths_reason && (
                <p className="muted" style={{ margin: 0 }}>
                  当日题材归因：<span className="up">{card.ths_reason}</span>
                </p>
              )}
            </Card>
          )}
        </>
      )}
      {!card && !error && !loading && (
        <div className="panel"><p className="muted">输入代码后点「查询」，一页看全该股的关键排雷信息。</p></div>
      )}
    </div>
  )
}

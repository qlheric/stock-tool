import { useCallback, useEffect, useState } from 'react'
import { api, type EtfCategory, type EtfItem, type EtfQualityResult, type EtfResult } from '../api/client'
import { stripPrefix, useRealtimeQuotes } from '../hooks/useRealtimeQuotes'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

function fmtWan(v: number | null | undefined): string {
  if (v === null || v === undefined) return '--'
  if (v >= 1e8) return `${(v / 1e8).toFixed(1)}亿`
  if (v >= 1e4) return `${(v / 1e4).toFixed(0)}万`
  return fmt(v)
}

/** 全面数据行：动量 + 规模/流动性 + 费率/溢价 + 炒作甄别 */
function EtfRow({ item, livePct }: { item: EtfItem; livePct?: number | null }) {
  const isOn = item.type === '场内'
  const pump = item.pump
  const pumpCls = pump?.pump_level === 'pump' ? 'pump-bad' : pump?.pump_level === 'watch' ? 'pump-warn' : ''
  const pct = livePct ?? item.pct_chg
  return (
    <div className="etf-item etf-item-full">
      <div className="etf-rank">{isOn ? 'Ⓞ' : '◈'}</div>
      <div className="etf-main">
        <div className="etf-head">
          <span className="etf-name">{item.name || `基金${item.symbol}`}</span>
          <span className="etf-code muted">{item.symbol}</span>
          <span className="etf-type-tag">{item.type}</span>
          {item.category && <span className="etf-cat-tag">{CAT_LABELS[item.category] || item.category}</span>}
          {pump && pump.pump_level !== 'normal' && (
            <span className={`pump-tag ${pumpCls}`} title={(pump.pump_reasons || []).join('；')}>
              {pump.pump_level === 'pump' ? '⚠ 炒作预警' : '⚠ 关注'}
            </span>
          )}
        </div>
        {/* 胜率指标：动量（高胜率因子） */}
        <div className="etf-metrics">
          {isOn ? (
            <>
              <span className="metric"><em>规模</em>{fmtWan(item.total_mv)}</span>
              <span className="metric"><em>成交额</em>{fmtWan(item.amount)}</span>
              <span className="metric"><em>换手</em>{fmt(item.turnover_rate)}%</span>
              <span className="metric"><em>溢价</em><span className={cls(item.premium_rate)}>{fmt(item.premium_rate)}%</span></span>
            </>
          ) : (
            <>
              <span className="metric"><em>净值</em>{fmt(item.nav)}</span>
              <span className="metric"><em>费率</em>{fmt(item.fee_rate)}%</span>
              <span className="metric"><em>跟踪</em>{item.track_index && item.track_index !== '跟踪指数' ? item.track_index : '指数'}</span>
            </>
          )}
        </div>
        {/* 动量 */}
        <div className="etf-mom">
          <span className="mom-label">动量</span>
          {[['1月', item.ret_1m], ['3月', item.ret_3m], ['6月', item.ret_6m], ['1年', item.ret_1y]].map(([label, v]) => (
            <span key={label as string} className={`mom-item ${cls(v as number | null)}`}>
              {label} {v != null ? `${(v as number) > 0 ? '+' : ''}${fmt(v as number)}%` : '--'}
            </span>
          ))}
        </div>
      </div>
      <div className="etf-right">
        <div className="etf-score">{item.score ?? '--'}</div>
        <div className={`etf-pct ${cls(pct)}`}>
          {pct != null && pct > 0 ? '+' : ''}
          {fmt(pct)}%
        </div>
      </div>
    </div>
  )
}

const CAT_LABELS: Record<string, string> = {
  broad: '宽基指数',
  industry: '行业主题',
  strategy: '策略红利',
  cross: '跨境海外',
  commodity: '商品债券',
}

const CATEGORY_ORDER = ['broad', 'industry', 'strategy', 'cross', 'commodity']

export default function EtfPage({ onBack }: { onBack: () => void }) {
  const [categories, setCategories] = useState<EtfCategory[]>([])
  const [cat, setCat] = useState('')
  const [kind, setKind] = useState<'all' | 'on' | 'off'>('all')
  const [result, setResult] = useState<EtfResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  // 搜索状态
  const [q, setQ] = useState('')
  const [searchResult, setSearchResult] = useState<EtfResult | null>(null)
  const [searching, setSearching] = useState(false)
  const [searchMode, setSearchMode] = useState(false)

  // 优质罗列（搜索协助板块）
  const [quality, setQuality] = useState<EtfQualityResult | null>(null)

  useEffect(() => {
    api.etfCategories().then(setCategories).catch(() => {})
    const apiAny = api as unknown as Record<string, unknown>
    if (typeof apiAny.etfQuality === 'function') {
      api.etfQuality(3).then(setQuality).catch(() => {})
    }
  }, [])

  const load = useCallback(async (c: string, k: 'all' | 'on' | 'off') => {
    setLoading(true)
    setError('')
    try {
      const apiAny = api as unknown as Record<string, unknown>
      if (typeof apiAny.etfScreen !== 'function') {
        setError('页面功能未就绪，请强制刷新（Ctrl+Shift+R）')
        setLoading(false)
        return
      }
      const r = await api.etfScreen(k, 10, c)
      setResult(r)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load(cat, kind)
  }, [cat, kind, load])

  const doSearch = useCallback(async (keyword: string) => {
    if (!keyword.trim()) {
      setSearchMode(false)
      setSearchResult(null)
      return
    }
    setSearching(true)
    setError('')
    try {
      const apiAny = api as unknown as Record<string, unknown>
      if (typeof apiAny.etfSearch !== 'function') {
        setError('页面功能未就绪，请强制刷新（Ctrl+Shift+R）')
        setSearching(false)
        return
      }
      const r = await api.etfSearch(keyword, 20)
      setSearchResult(r)
      setSearchMode(true)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSearching(false)
    }
  }, [])

  const clearSearch = () => {
    setQ('')
    setSearchMode(false)
    setSearchResult(null)
  }

  // 当前展示的数据（搜索模式 or 筛选模式）
  const display = searchMode ? searchResult : result
  const onList = searchMode ? searchResult?.on_market ?? [] : display?.on_market ?? []
  const offList = searchMode ? searchResult?.off_market ?? [] : display?.off_market ?? []

  // 盘中 2s 实时滚动：场内 ETF 涨跌跳动（场外无盘中价）
  const rt = useRealtimeQuotes(onList.map((e) => e.symbol))

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">ETF 筛选</span>
          <span className="stock-code">{searchMode ? '搜索结果' : '重要板块 · 严格标准'}</span>
        </div>
      </header>

      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 搜索框 */}
      <div className="panel" style={{ marginBottom: 12 }}>
        <div className="add-row">
          <input
            className="add-input"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && doSearch(q)}
            placeholder="搜索 ETF 名称或代码，如：通信 / 300 / 黄金 / 红利"
          />
          <button className="run-btn" style={{ padding: '9px 20px', fontSize: 13 }} onClick={() => doSearch(q)}>
            搜索
          </button>
          {searchMode && (
            <button className="back-btn" onClick={clearSearch}>返回筛选</button>
          )}
        </div>
        {searchMode && (
          <div className="hint muted" style={{ marginTop: 8 }}>
            搜索附带胜率指标：动量（1/3/6月/1年收益，权威高胜率因子）· 规模 · 流动性 · 溢价/费率
          </div>
        )}
      </div>

      {/* 优质罗列：搜索协助板块（非搜索模式显示，按板块聚合非炒作优质ETF） */}
      {!searchMode && quality && (
        <div className="panel quality-panel" style={{ marginBottom: 16 }}>
          <div className="panel-title-row">
            <h3 className="panel-title">✨ 优质 ETF 罗列（已甄别炒作）</h3>
            <span className="muted" style={{ fontSize: 11 }}>各板块非炒作优质标的 · 点击板块 Tab 查看详情</span>
          </div>
          <div className="quality-grid">
            {CATEGORY_ORDER.map((key) => {
              const block = quality[key as keyof EtfQualityResult]
              if (!block) return null
              const items = [...(block.on_market ?? []), ...(block.off_market ?? [])]
              if (items.length === 0) return null
              return (
                <div className="quality-col" key={key} onClick={() => setCat(key)}>
                  <div className="quality-col-label">{CAT_LABELS[key]}</div>
                  {items.map((e) => (
                    <div className="quality-item" key={e.symbol}>
                      <span className="quality-name">{e.name}</span>
                      <span className="quality-score">{fmt(e.score)}</span>
                      {e.ret_1y != null && (
                        <span className={`quality-ret ${cls(e.ret_1y)}`}>{e.ret_1y > 0 ? '+' : ''}{fmt(e.ret_1y)}%</span>
                      )}
                    </div>
                  ))}
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* 筛选模式：板块 Tab + 场内/场外 */}
      {!searchMode && (
        <>
          <div className="panel" style={{ marginBottom: 12 }}>
            <div className="cat-tabs">
              <button className={`cat-tab ${cat === '' ? 'active' : ''}`} onClick={() => setCat('')}>全部</button>
              {categories.map((c) => (
                <button key={c.key} className={`cat-tab ${cat === c.key ? 'active' : ''}`} onClick={() => setCat(c.key)}>
                  {c.label}
                </button>
              ))}
            </div>
            {cat && categories.find((c) => c.key === cat) && (
              <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
                {categories.find((c) => c.key === cat)?.desc}
              </div>
            )}
          </div>
          <div className="panel" style={{ marginBottom: 16 }}>
            <div className="screener-mode">
              <button className={`chart-tab ${kind === 'all' ? 'active' : ''}`} onClick={() => setKind('all')}>全部</button>
              <button className={`chart-tab ${kind === 'on' ? 'active' : ''}`} onClick={() => setKind('on')}>场内 ETF</button>
              <button className={`chart-tab ${kind === 'off' ? 'active' : ''}`} onClick={() => setKind('off')}>场外指数</button>
            </div>
            <div className="hint muted">
              ✅ 严格标准（排除"卖情绪"）：规模≥2亿 · 成交额≥1000万 · 溢价≤3% · 场外近1年≥5%且近3年为正 · 动量为正
            </div>
          </div>
        </>
      )}

      {loading || searching ? (
        <div className="loading">
          <div className="loader" />
          <p>{searching ? '搜索中（计算动量指标）…' : 'ETF 筛选中…'}</p>
        </div>
      ) : (
        <>
          {searchMode ? (
            <div className="panel">
              <h3 className="panel-title">搜索结果 · 场内 {onList.length} / 场外 {offList.length}</h3>
              <div className="etf-list">
                {onList.map((e) => <EtfRow key={`on-${e.symbol}`} item={e} livePct={rt[stripPrefix(e.symbol)]?.pct_chg} />)}
                {offList.map((e) => <EtfRow key={`off-${e.symbol}`} item={e} />)}
                {onList.length + offList.length === 0 && <div className="muted">未找到匹配的 ETF</div>}
              </div>
            </div>
          ) : (
            <>
              {(kind === 'all' || kind === 'on') && (
                <div className="panel" style={{ marginBottom: 16 }}>
                  <h3 className="panel-title">场内 ETF（{onList.length}）</h3>
                  <div className="etf-list">
                    {onList.map((e) => <EtfRow key={e.symbol} item={e} livePct={rt[stripPrefix(e.symbol)]?.pct_chg} />)}
                    {onList.length === 0 && <div className="muted">该板块暂无满足严格标准的场内ETF</div>}
                  </div>
                </div>
              )}
              {(kind === 'all' || kind === 'off') && (
                <div className="panel">
                  <h3 className="panel-title">场外指数基金（{offList.length}）</h3>
                  <div className="etf-list">
                    {offList.map((e) => <EtfRow key={e.symbol} item={e} />)}
                    {offList.length === 0 && <div className="muted">该板块暂无满足严格标准的场外指数基金</div>}
                  </div>
                </div>
              )}
            </>
          )}
        </>
      )}
    </div>
  )
}

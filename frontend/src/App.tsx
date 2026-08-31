import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, type DailyBrief, type Emotion, type EtfResult, type External, type FundOverview, type IndexQuote, type MarketNews, type MicroDragonResult, type MorningResult, type Overview, type RealPosition, type ReboundResult, type SearchResult, type TailResult, type WatchItem } from './api/client'
import RealPositionPanel from './components/RealPositionPanel'
import TempGauge from './components/TempGauge'
import StockPage from './components/StockPage'
import ScreenerPage from './components/ScreenerPage'
import AlertPage from './components/AlertPage'
import BacktestPage from './components/BacktestPage'
import ReportPage from './components/ReportPage'
import WatchPage from './components/WatchPage'
import SimPage from './components/SimPage'
import MorningPage from './components/MorningPage'
import TailPage from './components/TailPage'
import MicroDragonPage from './components/MicroDragonPage'
import ReboundPage from './components/ReboundPage'
import EtfPage from './components/EtfPage'
import IndexChartPage from './components/IndexChartPage'
import RiskPage from './components/RiskPage'
import MarketStructPage from './components/MarketStructPage'
import TrapPage from './components/TrapPage'
import KnowledgePage from './components/KnowledgePage'
import JournalPage from './components/JournalPage'
import StockCardPage from './components/StockCardPage'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

const FUTURES_NAMES: Record<string, string> = {
  IF0: '沪深300期指',
  IC0: '中证500期指',
  IH0: '上证50期指',
  IM0: '中证1000期指',
}

// 主页指数 key（腾讯 qt 代码，与 overview.indexes.code 一致）
const INDEX_KEYS = ['sh000001', 'sz399001', 'sz399006', 'sh000688', 'sh000300', 'sh000016', 'sh000905']

/** A股交易时段判定（工作日 9:30-15:00） */
function isTradingTime(): boolean {
  const now = new Date()
  const day = now.getDay()
  const t = now.getHours() * 60 + now.getMinutes()
  return day >= 1 && day <= 5 && t >= 570 && t <= 900
}

function IndexCard({ idx, onPick }: { idx: IndexQuote; onPick: (code: string) => void }) {
  return (
    <div className="index-card clickable" onClick={() => onPick(idx.code)} title={`查看 ${idx.name} K线`}>
      <div className="index-name">{idx.name}</div>
      <div className={`index-close ${cls(idx.pct_chg)}`}>{fmt(idx.close)}</div>
      <div className={`index-pct ${cls(idx.pct_chg)}`}>
        {idx.pct_chg >= 0 ? '+' : ''}
        {fmt(idx.pct_chg)}%
      </div>
      <div className="index-go">查看K线 →</div>
    </div>
  )
}

function BreadthBar({ up, down, flat }: { up: number; down: number; flat: number }) {
  const total = up + down + flat || 1
  return (
    <div className="breadth-block">
      <div className="breadth-bar">
        <div className="bar-up" style={{ width: `${(up / total) * 100}%` }} />
        <div className="bar-flat" style={{ width: `${(flat / total) * 100}%` }} />
        <div className="bar-down" style={{ width: `${(down / total) * 100}%` }} />
      </div>
      <div className="breadth-stats">
        <span className="up">上涨 {up}</span>
        <span className="flat">平盘 {flat}</span>
        <span className="down">下跌 {down}</span>
      </div>
    </div>
  )
}

/** 决策优先级分区容器：带编号徽章 + 标题 + 说明；wide=true 时在主页栅格中占满整行 */
function PrioritySection({ tag, title, desc, children, wide = false }: { tag: string; title: string; desc?: string; children: ReactNode; wide?: boolean }) {
  return (
    <section className={`priority-section${wide ? ' priority-wide' : ''}`}>
      <div className="priority-head">
        <span className="priority-tag">{tag}</span>
        <div className="priority-title-wrap">
          <h2 className="priority-title">{title}</h2>
          {desc && <p className="priority-desc">{desc}</p>}
        </div>
      </div>
      {children}
    </section>
  )
}

/** 自选股竖列展示（原横向滚动改为竖列，便于持仓盯盘） */
function WatchColumn({ items, onPick, onWatch }: { items: WatchItem[]; onPick: (code: string) => void; onWatch: () => void }) {
  return (
    <div className="panel watch-column-panel">
      <div className="panel-title-row">
        <h3 className="panel-title">⭐ 自选股 {items.length > 0 && <span className="watch-count">{items.length} 只</span>}</h3>
        <button className="mini-btn" onClick={onWatch}>管理 →</button>
      </div>
      {items.length === 0 ? (
        <p className="muted m-0">暂无自选股，点击「管理」添加关注标的，盘中在此竖列盯盘。</p>
      ) : (
        <div className="watch-column">
          {items.map((w) => (
            <div key={w.id} className={`watch-row ${cls(w.pct_chg)}`} onClick={() => onPick(w.symbol)}>
              <div className="watch-row-main">
                <span className="watch-row-name">{w.name || w.symbol}</span>
                <span className="watch-row-code">{w.symbol}</span>
                {w.group_name && w.group_name !== '默认' && <span className="watch-row-group">{w.group_name}</span>}
              </div>
              <div className="watch-row-quote">
                <span className="watch-row-close">{fmt(w.close)}</span>
                <span className="watch-row-pct">
                  {w.pct_chg != null && w.pct_chg > 0 ? '+' : ''}{fmt(w.pct_chg)}%
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function EmotionPanel({ emotion }: { emotion: Emotion }) {
  // 情绪语义色：冰点/退潮=绿(down)、震荡=灰(flat)、回暖/高潮=红(up)——A股红=好绿=坏
  const tone =
    emotion.emotion_phase === '冰点' || emotion.emotion_phase === '退潮' ? 'down'
    : emotion.emotion_phase === '震荡' ? 'flat'
    : 'up'
  // 圆环进度：分数 0~100 映射为圆周长比例（SVG stroke-dashoffset）
  const score = Math.min(100, Math.max(0, emotion.emotion_score))
  const R = 56
  const CIRC = 2 * Math.PI * R
  const offset = CIRC * (1 - score / 100)
  return (
    <div className="panel emotion-panel panel-spaced">
      <div className="panel-title-row">
        <h3 className="panel-title">市场情绪周期</h3>
      </div>
      <div className="emotion-body">
        {/* 圆环仪表盘：中心分数 + 阶段标签 */}
        <div className="emotion-gauge">
          <svg viewBox="0 0 120 120" className="emotion-ring-svg">
            <circle cx="60" cy="60" r={R} fill="none" stroke="rgba(201,169,98,0.1)" strokeWidth="8" />
            <circle
              cx="60" cy="60" r={R} fill="none" strokeWidth="8" strokeLinecap="round"
              strokeDasharray={CIRC} strokeDashoffset={offset}
              transform="rotate(-90 60 60)"
              className={`emotion-ring emotion-ring-${tone}`}
            />
          </svg>
          <div className="emotion-gauge-center">
            <span className="emotion-gauge-score">{emotion.emotion_score}</span>
            <span className={`emotion-gauge-phase ${tone}`}>{emotion.emotion_phase}</span>
          </div>
        </div>
        {/* 右侧：操作建议 + 5 指标 */}
        <div className="emotion-side">
          <p className="emotion-label">{emotion.label}</p>
          <div className="emotion-metrics">
            <div className="emotion-cell">
              <span className="emotion-k">涨停 / 跌停</span>
              <span className="emotion-v"><span className="up">{emotion.limit_up_count}</span> / <span className="down">{emotion.limit_down_count}</span></span>
            </div>
            <div className="emotion-cell">
              <span className="emotion-k">连板高度</span>
              <span className="emotion-v">{emotion.max_height} 板</span>
            </div>
            <div className="emotion-cell">
              <span className="emotion-k">昨日涨停今日表现</span>
              <span className={`emotion-v ${(emotion.prev_limit_up_avg_pct ?? 0) >= 0 ? 'up' : 'down'}`}>
                {emotion.prev_limit_up_avg_pct != null && emotion.prev_limit_up_avg_pct > 0 ? '+' : ''}
                {emotion.prev_limit_up_avg_pct ?? '--'}%
              </span>
            </div>
            <div className="emotion-cell">
              <span className="emotion-k">晋级率</span>
              <span className="emotion-v">{emotion.promotion_rate ?? '--'}%</span>
            </div>
            <div className="emotion-cell">
              <span className="emotion-k">上涨 / 下跌</span>
              <span className="emotion-v">{emotion.up_count} / {emotion.down_count}</span>
            </div>
          </div>
        </div>
      </div>
      <div className="hint muted mt-2">
        择时提示：情绪退潮期（昨日涨停今日闷杀）降低仓位或空仓；高潮期积极做多但防高标炸板。
      </div>
    </div>
  )
}

function ExternalPanel({ ext }: { ext: External }) {
  const market = Object.values(ext.market || {}).filter((m) => !m.item_name.includes('/'))
  const fx = Object.values(ext.market || {}).filter((m) => m.item_name.includes('/')).slice(0, 6)
  const futures = Object.entries(ext.futures || {})

  return (
    <div className="panel">
      <div className="panel-title-row">
        <h3 className="panel-title">外围市场</h3>
        <span className={`status-pill ${ext.source === 'realtime' ? '' : 'off'} text-xs pad-2-10`}>
          {ext.source === 'realtime' ? '● 实时滚动' : '● 日线收盘'}
          {ext.update_time && <span style={{ marginLeft: 6 }}>{ext.update_time}</span>}
        </span>
      </div>
      <div className="ext-grid">
        {market.map((m) => (
          <div className="ext-item" key={m.item_name}>
            <span className="ext-name">{m.item_name}</span>
            <span className={`ext-val ${cls(m.pct_chg)}`}>{fmt(m.close)}</span>
            <span className={`ext-pct ${cls(m.pct_chg)}`}>
              {m.pct_chg && m.pct_chg > 0 ? '+' : ''}
              {fmt(m.pct_chg)}%
            </span>
          </div>
        ))}
      </div>
      <h3 className="panel-title">股指期货基差</h3>
      <div className="ext-grid">
        {futures.map(([code, f]) => (
          <div className="ext-item" key={code}>
            <span className="ext-name">{FUTURES_NAMES[code] || code}</span>
            <span className={`ext-val ${cls(f.premium_rate)}`}>{fmt(f.basis)}</span>
            <span className={`ext-pct ${cls(f.premium_rate)}`}>
              {f.premium_rate && f.premium_rate > 0 ? '+' : ''}
              {fmt(f.premium_rate)}%
            </span>
          </div>
        ))}
      </div>
      <h3 className="panel-title">汇率</h3>
      <div className="ext-grid fx">
        {fx.map((m) => (
          <div className="ext-item" key={m.item_name}>
            <span className="ext-name">{m.item_name}</span>
            <span className={`ext-val ${cls(m.pct_chg)}`}>{fmt(m.close, 4)}</span>
            <span className={`ext-pct ${cls(m.pct_chg)}`}>
              {m.pct_chg && m.pct_chg > 0 ? '+' : ''}
              {fmt(m.pct_chg)}%
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

/** 个股搜索框 */
function SearchBox({ onPick }: { onPick: (code: string) => void }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState<SearchResult[]>([])
  const [focused, setFocused] = useState(false)

  useEffect(() => {
    if (!q.trim() || q.trim().length < 2) {
      setResults([])
      return
    }
    const t = setTimeout(async () => {
      try {
        const r = await api.search(q.trim())
        setResults(r)
      } catch {
        setResults([])
      }
    }, 250)
    return () => clearTimeout(t)
  }, [q])

  return (
    <div className="search-box">
      <input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onFocus={() => setFocused(true)}
        onBlur={() => setTimeout(() => setFocused(false), 200)}
        placeholder="输入代码或名称，如 600519 / 茅台"
        onKeyDown={(e) => {
          if (e.key === 'Enter' && results.length > 0) {
            onPick(results[0].symbol)
            setQ('')
          }
        }}
      />
      {focused && results.length > 0 && (
        <div className="search-drop">
          {results.map((r) => (
            <div
              key={r.ts_code}
              className="search-item"
              onMouseDown={() => {
                onPick(r.symbol)
                setQ('')
              }}
            >
              <span className="search-name">{r.name}</span>
              <span className="search-code">{r.symbol}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function MoreMenu({ items }: { items: { icon: string; label: string; onClick: () => void }[] }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  return (
    <div className="more-menu" ref={ref}>
      <button
        className={`nav-btn ${open ? 'more-open' : ''}`}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <span className="nav-ico">☰</span>更多
        <span className={`more-caret ${open ? 'caret-up' : ''}`}>▾</span>
      </button>
      {open && (
        <div className="more-dropdown" role="menu">
          {items.map((it) => (
            <button
              key={it.label}
              className="more-item"
              role="menuitem"
              onClick={() => {
                setOpen(false)
                it.onClick()
              }}
            >
              <span className="nav-ico">{it.icon}</span>
              {it.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function MobileQrModal({ onClose }: { onClose: () => void }) {
  const [url, setUrl] = useState('')
  const [qrSrc, setQrSrc] = useState('')
  const [err, setErr] = useState('')

  useEffect(() => {
    let cancelled = false
    // 取后端探测的局域网地址（生产部署时手机可访问）
    fetch('/api/v1/qr/lan-url')
      .then((r) => r.json())
      .then((b) => {
        if (cancelled || b.code !== 0 || !b.data?.url) throw new Error(b.msg || '获取地址失败')
        setUrl(b.data.url)
        setQrSrc(`/api/v1/qr/url?text=${encodeURIComponent(b.data.url)}`)
      })
      .catch((e: unknown) => !cancelled && setErr(e instanceof Error ? e.message : String(e)))
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="modal-mask" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <button className="modal-close" onClick={onClose}>✕</button>
        <h3 className="modal-title">📱 手机访问</h3>
        {err ? (
          <div className="error-banner">⚠ {err}</div>
        ) : !url ? (
          <div className="modal-loading"><div className="loader" /></div>
        ) : (
          <>
            <div className="qr-box">
              <img src={qrSrc} alt="访问二维码" width={220} height={220} />
            </div>
            <p className="qr-tip">用微信「扫一扫」即可打开本工具</p>
            <div className="qr-url">
              <span>{url}</span>
              <button
                className="chart-tab"
                onClick={() => {
                  navigator.clipboard?.writeText(url).catch(() => undefined)
                }}
              >
                复制
              </button>
            </div>
            <p className="qr-note">提示：IP 变化后二维码会自动更新；建议在路由器中为本机绑定固定 IP。</p>
          </>
        )}
      </div>
    </div>
  )
}

function MarketOverview({
  onPick,
  onIndexPick,
  onScreener,
  onAlerts,
  onBacktest,
  onReport,
  onWatch,
  onSim,
  onMorning,
  onTail,
  onDragon,
  onRebound,
  onEtf,
  onRisk,
  onStruct,
  onTrap,
  onKnowledge,
  onJournal,
  onStockCard,
}: {
  onPick: (code: string) => void
  onIndexPick: (code: string) => void
  onScreener: () => void
  onAlerts: () => void
  onBacktest: () => void
  onReport: () => void
  onWatch: () => void
  onSim: () => void
  onMorning: () => void
  onTail: () => void
  onDragon: () => void
  onRebound: () => void
  onEtf: () => void
  onRisk: () => void
  onStruct: () => void
  onTrap: () => void
  onKnowledge: () => void
  onJournal: () => void
  onStockCard: () => void
}) {
  const [overview, setOverview] = useState<Overview | null>(null)
  const [external, setExternal] = useState<External | null>(null)
  const [etf, setEtf] = useState<EtfResult | null>(null)
  const [fund, setFund] = useState<FundOverview | null>(null)
  const [emotion, setEmotion] = useState<Emotion | null>(null)
  const [news, setNews] = useState<MarketNews | null>(null)
  const [brief, setBrief] = useState<DailyBrief | null>(null)
  const [morningTop, setMorningTop] = useState<MorningResult | null>(null)
  const [tailTop, setTailTop] = useState<TailResult | null>(null)
  const [dragonTop, setDragonTop] = useState<MicroDragonResult | null>(null)
  const [reboundTop, setReboundTop] = useState<ReboundResult | null>(null)
  const [watchItems, setWatchItems] = useState<WatchItem[]>([])
  const [watchLoaded, setWatchLoaded] = useState(false)
  // 真实持仓（主页持仓板块，自选上方）
  const [realPositions, setRealPositions] = useState<RealPosition[]>([])
  const [realLoaded, setRealLoaded] = useState(false)
  const [realRt, setRealRt] = useState<Record<string, { close: number | null; pct_chg: number | null }>>({})
  const [intradayFrozen, setIntradayFrozen] = useState(false)
  // 盘中 2s 实时滚动：key → {close, pct_chg, change}（指数），自选股直接更新 watchItems
  const [rtQuotes, setRtQuotes] = useState<Record<string, { close: number | null; pct_chg: number | null; change: number | null }>>({})
  // 盘中 2s 滚动：功能精选（早盘宝/盘尾宝）入选股票现价
  const [featureRt, setFeatureRt] = useState<Record<string, { close: number | null; pct_chg: number | null }>>({})
  // ref：让 2s 定时器读到最新自选/精选列表（闭包不随 state 更新）
  const watchRef = useRef<WatchItem[]>([])
  const featureRef = useRef<string[]>([])
  const realRef = useRef<RealPosition[]>([])
  watchRef.current = watchItems
  realRef.current = realPositions
  featureRef.current = [
    ...(morningTop?.results.map((r) => r.symbol) ?? []),
    ...(tailTop?.results.map((r) => r.symbol) ?? []),
    ...(reboundTop?.watch_pool?.map((r) => r.symbol) ?? []),
    ...(etf?.on_market?.map((e) => e.symbol) ?? []),
  ]
  const [error, setError] = useState('')
  const [showQr, setShowQr] = useState(false)
  // 非交易日（2026-08-29）：主页显示"非交易日"状态，不摆过期行情
  const nonTrading = overview != null && overview.is_trade_day === false
  const weekdayName = ['日', '一', '二', '三', '四', '五', '六'][new Date().getDay()]

  useEffect(() => {
    let cancelled = false
    async function load() {
      try {
        // 并行加载（各接口均有服务端缓存，互不阻塞）
        const apiAny = api as unknown as Record<string, unknown>
        const hasFund = typeof apiAny.fundOverview === 'function'
        const [ov, ext, etfData, fundData, emoData, watchData, realData] = await Promise.all([
          api.overview(),
          api.external(),
          api.etfScreen('all', 5).catch(() => null),
          hasFund ? api.fundOverview().catch(() => null) : Promise.resolve(null),
          typeof apiAny.emotion === 'function' ? api.emotion().catch(() => null) : Promise.resolve(null),
          api.watchlist().catch(() => null), // 自选股价格随刷新滚动
          api.realPositions().catch(() => null), // 真实持仓（手动录入）
        ])
        // 日内熔断状态（frozen 时主页顶部红色横幅）
        let frozen = false
        let briefData = null
        try {
          const [intraday, b] = await Promise.all([
            api.riskIntradayStatus().catch(() => null),
            api.dailyBrief().catch(() => null),
          ])
          frozen = !!intraday?.frozen
          briefData = b
        } catch { /* 降级：无状态不显示横幅 */ }
        if (!cancelled) {
          setOverview(ov)
          setExternal(ext)
          if (etfData) setEtf(etfData)
          if (fundData) setFund(fundData)
          if (emoData) setEmotion(emoData)
          if (watchData) setWatchItems(watchData)
          setWatchLoaded(true)
          if (realData) setRealPositions(realData)
          setRealLoaded(true)
          setIntradayFrozen(frozen)
          if (briefData) setBrief(briefData)
        }
      } catch (e: unknown) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e))
      }
    }
    // 功能精选（早盘宝/盘尾宝/微龙战法），失败静默降级
    async function loadFeatures() {
      const apiAny = api as unknown as Record<string, unknown>
      const [m, t, d, r, w] = await Promise.all([
        typeof apiAny.morningScreen === 'function' ? api.morningScreen(3).catch(() => null) : Promise.resolve(null),
        typeof apiAny.tailScreen === 'function' ? api.tailScreen(3, 70).catch(() => null) : Promise.resolve(null),
        typeof apiAny.microDragon === 'function' ? api.microDragon(3).catch(() => null) : Promise.resolve(null),
        typeof apiAny.reboundScreen === 'function' ? api.reboundScreen(3).catch(() => null) : Promise.resolve(null),
        api.watchlist().catch(() => [] as WatchItem[]),
      ])
      if (m) setMorningTop(m)
      if (t) setTailTop(t)
      if (d) setDragonTop(d)
      if (r) setReboundTop(r)
      if (w) setWatchItems(w)
      setWatchLoaded(true)
    }
    load()
    loadFeatures()
    // 财经快讯：每 30 分钟刷新（板块标注实时消息，独立于 15s 行情轮询）
    async function loadNews() {
      try {
        const apiAny = api as unknown as Record<string, unknown>
        if (typeof apiAny.marketNews === 'function') {
          const nd = await api.marketNews()
          if (!cancelled) setNews(nd)
        }
      } catch { /* 静默 */ }
    }
    loadNews()
    const newsTimer = setInterval(loadNews, 30 * 60 * 1000)
    // 盘中实时滚动：交易日 9:30-15:00 每 15s 全量刷新；盘外每 60s（4 tick）
    let tick = 0
    const timer = setInterval(() => {
      const now = new Date()
      const day = now.getDay()
      const t = now.getHours() * 60 + now.getMinutes()
      const trading = day >= 1 && day <= 5 && t >= 570 && t <= 900
      tick++
      if (trading || tick % 4 === 0) load()
    }, 15000)
    // 盘中 2s 轻量滚动：仅拉腾讯 qt 实时报价（7 指数 + 自选 + 功能精选），不触发全量快照
    let tradingNow = isTradingTime()
    const rtTimer = setInterval(async () => {
      tradingNow = isTradingTime()
      if (!tradingNow) return
      try {
        const watchSymbols = watchRef.current.map((w) => w.symbol)
        const featureSymbols = featureRef.current
        const realSymbols = realRef.current.map((p) => p.symbol)
        // 显式传参（带前缀指数 + 自选 + 精选 + 真实持仓）
        const needExtra = featureSymbols.length > 0 || realSymbols.length > 0
        const symbolsParam = needExtra
          ? [...INDEX_KEYS, ...watchSymbols, ...featureSymbols, ...realSymbols].join(',')
          : ''
        const data = await api.realtimeQuotes(symbolsParam)
        const indexMap: Record<string, { close: number | null; pct_chg: number | null; change: number | null }> = {}
        const watchUpdates: Record<string, { close: number | null; pct_chg: number | null }> = {}
        const featureMap: Record<string, { close: number | null; pct_chg: number | null }> = {}
        const realMap: Record<string, { close: number | null; pct_chg: number | null }> = {}
        for (const q of data.quotes) {
          if (INDEX_KEYS.includes(q.key)) {
            indexMap[q.key] = { close: q.close, pct_chg: q.pct_chg, change: q.change }
          } else if (watchSymbols.includes(q.symbol)) {
            watchUpdates[q.symbol] = { close: q.close, pct_chg: q.pct_chg }
          } else if (realSymbols.includes(q.symbol)) {
            realMap[q.symbol] = { close: q.close, pct_chg: q.pct_chg }
          } else {
            featureMap[q.symbol] = { close: q.close, pct_chg: q.pct_chg }
          }
        }
        if (Object.keys(indexMap).length) setRtQuotes(indexMap)
        const watchChanged = Object.keys(watchUpdates)
        if (watchChanged.length) {
          setWatchItems((prev) =>
            prev.map((w) => {
              const u = watchUpdates[w.symbol]
              return u ? { ...w, close: u.close, pct_chg: u.pct_chg } : w
            })
          )
        }
        if (Object.keys(featureMap).length) setFeatureRt(featureMap)
        if (Object.keys(realMap).length) setRealRt(realMap)
      } catch {
        /* 静默：单次拉取失败不打断滚动 */
      }
    }, 2000)
    return () => {
      cancelled = true
      clearInterval(timer)
      clearInterval(rtTimer)
      clearInterval(newsTimer)
    }
  }, [])

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <span className="logo-dot" />
          <h1>StockPulse <span className="brand-sub">· 市场脉搏</span></h1>
        </div>
        <nav className="main-nav">
          {/* 组① 风控 · 市场结构/排雷/风控 */}
          <div className="nav-group">
            <button className="nav-btn" onClick={onStruct} title="市场结构 · 龙虎榜/概念热度/北向资金/连板梯队">
              <span className="nav-ico">📊</span>结构
            </button>
            <button className="nav-btn" onClick={onTrap} title="个股排雷 · 财务暴雷/限售解禁/股权质押">
              <span className="nav-ico">🛑</span>排雷
            </button>
            <button className="nav-btn" onClick={onRisk} title="风控中心 · 年度收益/回撤预警/交易计划/持仓集中度">
              <span className="nav-ico">🛡</span>风控
            </button>
          </div>
          <div className="nav-divider" />
          {/* 组② 战法 · 微龙/A杀反抽 */}
          <div className="nav-group">
            <button className="nav-btn dragon-nav-btn" onClick={onDragon} title="微龙战法 · 产业研究精选">
              <span className="nav-ico dragon-ico">🐉</span>微龙战法
            </button>
            <button className="nav-btn" data-feature="rebound" onClick={onRebound} title="A杀反抽 · 妖股/龙头A字杀跌反抽">
              <span className="nav-ico">⚡</span>A杀反抽
            </button>
          </div>
          <div className="nav-divider" />
          {/* 组③ 工具 · 盯盘/预警/选股 */}
          <div className="nav-group">
            <button className="nav-btn" onClick={onWatch}>
              <span className="nav-ico">◎</span>自选盯盘
            </button>
            <button className="nav-btn" onClick={onAlerts}>
              <span className="nav-ico">◉</span>预警
            </button>
            <button className="nav-btn" onClick={onScreener}>
              <span className="nav-ico">⌕</span>选股器
            </button>
          </div>
          <div className="nav-divider" />
          <MoreMenu
            items={[
              { icon: '☀', label: '早盘宝', onClick: onMorning },
              { icon: '☾', label: '盘尾宝', onClick: onTail },
              { icon: '▤', label: 'ETF', onClick: onEtf },
              { icon: '⟲', label: '回测', onClick: onBacktest },
              { icon: '▤', label: '复盘', onClick: onReport },
              { icon: '◈', label: '模拟盘', onClick: onSim },
              { icon: '📚', label: '战法知识库', onClick: onKnowledge },
              { icon: '📓', label: '交易日记', onClick: onJournal },
              { icon: '🃏', label: '个股速查卡', onClick: onStockCard },
              { icon: '▦', label: '手机访问', onClick: () => setShowQr(true) },
            ]}
          />
        </nav>
        <div className="topbar-right">
          <SearchBox onPick={onPick} />
          {overview && <span className="stat-time">{overview.breadth.stat_time}</span>}
          <span className="status-pill">● 实时</span>
        </div>
      </header>

      {showQr && <MobileQrModal onClose={() => setShowQr(false)} />}

      {error && <div className="error-banner">⚠ {error}</div>}

      {intradayFrozen && (
        <div className="error-banner text-lg fw-600" style={{ borderColor: 'rgba(255, 107, 107, .6)' }}>
          🛑 今日已触发日内熔断（当日亏损 ≥2%）：停止开新仓，持仓按卖出信号处理。
        </div>
      )}

      {/* 每日决策摘要（今日结论） */}
      {brief && (
        <div className="panel panel-spaced" style={{ borderColor: 'rgba(212,175,55,.45)' }}>
          {brief.is_trade_day === false ? (
            <>
              <div className="panel-title-row">
                <h3 className="panel-title">📋 最近交易日结论 · {brief.data_date || brief.trade_date}（仅供复盘参考）</h3>
              </div>
              <p className="brief-conclusion">
                {brief.conclusion || `🏖️ 今日休市，最近交易日 ${brief.data_date || brief.trade_date} 的结论仅供复盘参考。`}
              </p>
            </>
          ) : (
            <>
              <div className="panel-title-row">
                <h3 className="panel-title">
                  今日结论 · {brief.data_date || brief.trade_date}
                  {brief.data_date && overview?.trade_date && brief.data_date !== overview.trade_date && (
                    <span className="muted text-sm ml-2 fw-400">
                      （盘前 · 数据截至 {brief.data_date}，开盘后更新）
                    </span>
                  )}
                </h3>
                {brief.position && (
                  <span className={`money-gate-label ${brief.position.position_pct >= 50 ? 'up' : brief.position.position_pct <= 20 ? 'down' : ''} text-lg`}>
                    建议仓位 {brief.position.position_pct}% · {brief.position.suggestion}
                  </span>
                )}
              </div>
              <p className="brief-conclusion">{brief.conclusion}</p>
              {brief.directions.length > 0 && (
                <div className="ladder-chips mt-2">
                  {brief.directions.map((d) => <span key={d} className="ladder-chip base">{d}</span>)}
                </div>
              )}
              {brief.risks.length > 0 && (
                <div className="strategy-monitor fail mt-3 mb-0">⚠ {brief.risks.join('；')}</div>
              )}
            </>
          )}
        </div>
      )}

      {/* 非交易日状态（2026-08-29）：休市日主页显示休市提示，不展示过期行情 */}
      {nonTrading && (
        <div className="panel non-trading-panel">
          <div className="non-trading-title">🏖️ 今日非交易日 · 周{weekdayName}</div>
          <div className="non-trading-desc">
            休市日不展示过期行情 · 最近交易日 <b>{overview?.trade_date ?? '—'}</b>
            {overview?.next_trade_date && (
              <> · 下一交易日 <b>{overview.next_trade_date}</b>（8:30 盘前数据自动恢复）</>
            )}
          </div>
        </div>
      )}

      {/* 主页五分区（栅格：① 择时 / ② 盯盘 / ⑤ 参考占满行，③ 方向 / ④ 选股 双列并排） */}
      <div className="home-grid">
      {/* ① 择时：先定仓位（少亏靠择时，选股只占小部分） */}
      {overview && !nonTrading && (
        <PrioritySection
          tag="① 择时"
          title="市场情绪 · 仓位闸门"
          desc="先定仓位再谈选股——少亏靠择时：情绪退潮→轻仓/空仓，回暖→加仓。"
          wide
        >
          {/* 市场情绪周期（择时闸门） */}
          {emotion && <EmotionPanel emotion={emotion} />}
          <section className="mid-row">
            <div className="panel temp-panel">
              <h3 className="panel-title">市场温度计</h3>
              <TempGauge temp={overview.temperature} />
            </div>
            <div className="panel breadth-panel">
              <h3 className="panel-title">涨跌分布</h3>
              <BreadthBar up={overview.breadth.up} down={overview.breadth.down} flat={overview.breadth.flat} />
              <div className="limit-row">
                <span className="up">涨停 {overview.breadth.limit_up}</span>
                <span className="down">跌停 {overview.breadth.limit_down}</span>
                <span className="flat">活跃度 {fmt(overview.breadth.activity)}</span>
              </div>
            </div>
          </section>
        </PrioritySection>
      )}

      {/* ② 盯盘：真实持仓（自选上方）+ 自选股竖列 */}
      {(realLoaded || watchLoaded) && (
        <PrioritySection
          tag="② 盯盘"
          title="持仓 · 自选股"
          desc="持仓纪律：赚钱重仓、亏钱轻仓空仓、破位快止损。"
          wide
        >
          {realLoaded && (
            <RealPositionPanel
              positions={realPositions}
              rt={realRt}
              onPick={onPick}
              onRefresh={() => {
                api.realPositions().then(setRealPositions).catch(() => undefined)
              }}
            />
          )}
          <WatchColumn items={watchItems} onPick={onPick} onWatch={onWatch} />
        </PrioritySection>
      )}

      {/* ③ 方向：判断资金与题材往哪走 */}
      {overview && !nonTrading && (
        <PrioritySection
          tag="③ 方向"
          title="市场脉搏 · 资金与题材"
          desc="判断主力资金流向与当日题材催化，决定做哪个方向。"
        >
          <section className="index-row">
            {overview.indexes.slice(0, 7).map((idx) => {
              const rt = rtQuotes[idx.code]
              const live = rt
                ? {
                    close: rt.close ?? idx.close,
                    pct_chg: rt.pct_chg ?? idx.pct_chg,
                    change: rt.change ?? idx.change,
                  }
                : null
              return (
                <IndexCard
                  key={idx.code}
                  idx={live ? { ...idx, ...live } : idx}
                  onPick={(sinaCode) => onIndexPick(sinaCode.replace(/[a-z]/gi, ''))}
                />
              )
            })}
          </section>

          {/* 当日资金概览（主力流入流出 + 行业TOP） */}
          {fund && (
            <div className="panel fund-panel">
              <div className="panel-title-row">
                <h3 className="panel-title">当日资金</h3>
                <span className={`fund-total ${fund.total_main_inflow >= 0 ? 'up' : 'down'}`}>
                  主力净流入 {fund.total_main_inflow >= 0 ? '+' : ''}
                  {fmt(fund.total_main_inflow)} 亿
                </span>
              </div>
              <div className="fund-grid">
                <div className="fund-col">
                  <div className="fund-label">主力流入 {fund.inflow_count} 家</div>
                  {fund.top_inflow.slice(0, 4).map((s) => (
                    <div className="fund-item" key={s.symbol}>
                      <span className="fund-name">{s.name}</span>
                      <span className="fund-net up">+{fmt(s.net)}亿</span>
                    </div>
                  ))}
                </div>
                <div className="fund-col">
                  <div className="fund-label">主力流出 {fund.outflow_count} 家</div>
                  {fund.top_outflow.slice(0, 4).map((s) => (
                    <div className="fund-item" key={s.symbol}>
                      <span className="fund-name">{s.name}</span>
                      <span className="fund-net down">{fmt(s.net)}亿</span>
                    </div>
                  ))}
                </div>
                <div className="fund-col">
                  <div className="fund-label">行业流入 TOP</div>
                  {fund.industry_top_in.slice(0, 4).map((s) => (
                    <div className="fund-item" key={s.industry}>
                      <span className="fund-name">{s.industry}</span>
                      <span className="fund-net up">+{fmt(s.net)}亿</span>
                    </div>
                  ))}
                </div>
                <div className="fund-col">
                  <div className="fund-label">{fund.industry_top_out.length > 0 && fund.industry_top_out[0].net < 0 ? '行业流出 TOP' : '行业流入最少'}</div>
                  {fund.industry_top_out.slice(0, 4).map((s) => (
                    <div className="fund-item" key={s.industry}>
                      <span className="fund-name">{s.industry}</span>
                      <span className={`fund-net ${s.net < 0 ? 'down' : 'flat'}`}>
                        {s.net < 0 ? '' : '+'}
                        {fmt(s.net)}亿
                      </span>
                    </div>
                  ))}
                  {fund.industry_top_out.length === 0 && <span className="muted">暂无数据</span>}
                </div>
              </div>
            </div>
          )}

          {/* 实时快讯 · 利好利空（板块标注，每 30 分钟更新） */}
          {news && (news.bullish.length > 0 || news.bearish.length > 0) && (
            <div className="panel news-panel">
              <div className="panel-title-row">
                <h3 className="panel-title">实时快讯 · 利好利空</h3>
                <span className="muted text-sm">每 30 分钟更新 · 无用消息自动过滤</span>
              </div>
              <div className="news-home-grid">
                <div className="news-home-col">
                  <div className="news-home-label up">📈 利好</div>
                  {news.bullish.slice(0, 6).map((n, i) => (
                    <div className="news-home-item" key={`b${i}`} title={`${n.title}\n${n.publish_time}${n.url ? '\n' + n.url : ''}`}>
                      {n.sector && <span className="news-sector-tag up">{n.sector.split('、').slice(0, 2).join('·')}</span>}
                      {n.important && <span className="news-important-tag">重要</span>}
                      <span className="news-home-title">{n.title}</span>
                      <span className="news-home-time muted">{n.publish_time.slice(11, 16)}</span>
                    </div>
                  ))}
                  {news.bullish.length === 0 && <span className="muted">暂无利好</span>}
                </div>
                <div className="news-home-col">
                  <div className="news-home-label down">📉 利空</div>
                  {news.bearish.slice(0, 6).map((n, i) => (
                    <div className="news-home-item" key={`s${i}`} title={`${n.title}\n${n.publish_time}${n.url ? '\n' + n.url : ''}`}>
                      {n.sector && <span className="news-sector-tag down">{n.sector.split('、').slice(0, 2).join('·')}</span>}
                      {n.important && <span className="news-important-tag">重要</span>}
                      <span className="news-home-title">{n.title}</span>
                      <span className="news-home-time muted">{n.publish_time.slice(11, 16)}</span>
                    </div>
                  ))}
                  {news.bearish.length === 0 && <span className="muted">暂无利空</span>}
                </div>
              </div>
            </div>
          )}
        </PrioritySection>
      )}

      {/* ④ 选股：最后才选股（早盘/盘尾/微龙/超跌反弹，严格门槛宁缺毋滥） */}
      {(morningTop || tailTop || dragonTop || reboundTop) && !nonTrading && (
        <PrioritySection
          tag="④ 选股"
          title="今日机会 · 功能直通车"
          desc="最后一步才是选股：早盘宝 / 盘尾宝 / 微龙战法 / 龙头超跌反弹，严格门槛宁缺毋滥。"
        >
          <div className="panel feature-panel">
            <h3 className="panel-title">今日精选 · 功能直通车</h3>
            <div className="feature-grid">
              {morningTop && (
                <div className="feature-col">
                  <div className="feature-head">
                    <span className="feature-name">☀ 早盘宝</span>
                    <button className="mini-btn" onClick={onMorning}>进入 →</button>
                  </div>
                  {morningTop.results.length > 0 ? (
                    morningTop.results.slice(0, 3).map((r) => {
                      const fp = featureRt[r.symbol]
                      const fpct = fp?.pct_chg ?? r.pct_chg
                      return (
                        <div className="feature-item" key={r.symbol} onClick={() => onPick(r.symbol)}>
                          <span className="feature-stock">{r.name}</span>
                          <span className="feature-score">{fmt(r.score)}</span>
                          <span className={`feature-pct ${fpct >= 0 ? 'up' : 'down'}`}>
                            {fpct > 0 ? '+' : ''}{fmt(fpct)}%
                          </span>
                        </div>
                      )
                    })
                  ) : <span className="muted">今日无入选</span>}
                  {morningTop.gate && (
                    <div className="feature-gate" style={{ color: morningTop.gate.gate === 'red' ? 'var(--up)' : morningTop.gate.gate === 'green' ? 'var(--down)' : '#ffd98a' }}>
                      {morningTop.gate.label}
                    </div>
                  )}
                </div>
              )}
              {tailTop && (
                <div className="feature-col">
                  <div className="feature-head">
                    <span className="feature-name">☾ 盘尾宝</span>
                    <button className="mini-btn" onClick={onTail}>进入 →</button>
                  </div>
                  {tailTop.results.length > 0 ? (
                    tailTop.results.slice(0, 3).map((r) => {
                      const fp = featureRt[r.symbol]
                      const fpct = fp?.pct_chg ?? r.pct_chg
                      return (
                        <div className="feature-item" key={r.symbol} onClick={() => onPick(r.symbol)}>
                          <span className="feature-stock">{r.name}</span>
                          <span className="feature-score">{fmt(r.composite_score)}</span>
                          <span className={`feature-pct ${(fpct ?? 0) >= 0 ? 'up' : 'down'}`}>
                            {fpct != null && fpct > 0 ? '+' : ''}{fmt(fpct)}%
                          </span>
                        </div>
                      )
                    })
                  ) : <span className="muted">今日无入选</span>}
                  {tailTop.position && (
                    <div className="feature-position">仓位 {tailTop.position.position_pct}% · {tailTop.position.suggestion}</div>
                  )}
                </div>
              )}
              {dragonTop && (
                <div className="feature-col">
                  <div className="feature-head">
                    <span className="feature-name">🐉 微龙战法</span>
                    <button className="mini-btn" onClick={onDragon}>进入 →</button>
                  </div>
                  {dragonTop.results.length > 0 ? (
                    dragonTop.results.slice(0, 3).map((r) => (
                      <div className="feature-item" key={r.symbol} onClick={() => onPick(r.symbol)}>
                        <span className="feature-stock">{r.name}</span>
                        <span className="feature-score">{fmt(r.score)}</span>
                        <span className="feature-tag">{r.margin_trend}</span>
                      </div>
                    ))
                  ) : <span className="muted">今日无入选</span>}
                </div>
              )}
              {reboundTop && (
                <div className="feature-col">
                  <div className="feature-head">
                    <span className="feature-name">⚡ A杀反抽</span>
                    <button className="mini-btn" onClick={onRebound}>进入 →</button>
                  </div>
                  {(reboundTop.today_triggers?.length ?? 0) > 0 ? (
                    reboundTop.today_triggers.slice(0, 3).map((r) => (
                      <div className="feature-item" key={r.symbol} onClick={() => onPick(r.symbol)}>
                        <span className="feature-stock">{r.name}</span>
                        <span className="feature-score">可布局</span>
                        <span className="feature-tag">{r.pattern}</span>
                      </div>
                    ))
                  ) : (
                    <span className="muted">观察池 {(reboundTop.watch_pool?.length ?? 0)} 只 · 等待时机</span>
                  )}
                </div>
              )}
            </div>
          </div>
        </PrioritySection>
      )}

      {/* ⑤ 参考：ETF 优选 + 外围市场 */}
      {(etf || external) && !nonTrading && (
        <PrioritySection
          tag="⑤ 参考"
          wide
          title="ETF 优选 · 外围市场"
          desc="资产配置与隔夜外围参考。"
        >
          {/* ETF 优选板块（主页直接展示，场内/场外分开） */}
          {etf && (
            <div className="panel etf-home">
              <div className="panel-title-row">
                <h3 className="panel-title">ETF 优选</h3>
                <button className="mini-btn" onClick={onEtf}>查看全部 →</button>
              </div>
              <div className="etf-home-grid">
                <div className="etf-home-col">
                  <div className="etf-home-label">场内 ETF</div>
                  {(etf.on_market ?? []).map((e) => {
                    const fp = featureRt[e.symbol]
                    const fpct = fp?.pct_chg ?? e.pct_chg
                    return (
                      <div className="etf-home-item" key={e.symbol}>
                        <span className="etf-home-name">{e.name}</span>
                        <span className="etf-home-score">{fmt(e.score)}</span>
                        <span className={`etf-home-pct ${cls(fpct)}`}>
                          {fpct != null && fpct > 0 ? '+' : ''}
                          {fmt(fpct)}%
                        </span>
                      </div>
                    )
                  })}
                  {(etf.on_market ?? []).length === 0 && <div className="muted">暂无数据</div>}
                </div>
                <div className="etf-home-col">
                  <div className="etf-home-label">场外指数</div>
                  {(etf.off_market ?? []).map((e) => (
                    <div className="etf-home-item" key={e.symbol}>
                      <span className="etf-home-name">{e.name || `基金${e.symbol}`}</span>
                      <span className="etf-home-score">{fmt(e.score)}</span>
                      <span className="etf-home-ret">
                        {e.ret_1y != null && `1年${e.ret_1y > 0 ? '+' : ''}${fmt(e.ret_1y)}%`}
                      </span>
                    </div>
                  ))}
                  {(etf.off_market ?? []).length === 0 && <div className="muted">暂无数据</div>}
                </div>
              </div>
            </div>
          )}
          {external && <ExternalPanel ext={external} />}
        </PrioritySection>
      )}
      </div>
    </>
  )
}

type View =
  | { kind: 'market' }
  | { kind: 'screener' }
  | { kind: 'alerts' }
  | { kind: 'backtest' }
  | { kind: 'report' }
  | { kind: 'watch' }
  | { kind: 'sim' }
  | { kind: 'morning' }
  | { kind: 'tail' }
  | { kind: 'dragon' }
  | { kind: 'rebound' }
  | { kind: 'etf' }
  | { kind: 'risk' }
  | { kind: 'struct' }
  | { kind: 'trap' }
  | { kind: 'knowledge' }
  | { kind: 'journal' }
  | { kind: 'stockcard' }
  | { kind: 'stock'; code: string }
  | { kind: 'index'; code: string }

function AuthGate({ onAuthed }: { onAuthed: () => void }) {
  const [token, setToken] = useState('')
  const [checking, setChecking] = useState(true)

  useEffect(() => {
    // 已有 token，直接通过
    try {
      if (localStorage.getItem('stockpulse_token')) {
        onAuthed()
        return
      }
    } catch { /* ignore */ }
    // 无 token：探测后端是否启用鉴权（health 豁免鉴权，用 overview 探测）
    let cancelled = false
    fetch('/api/v1/market/overview')
      .then((r) => {
        if (r.status === 401) {
          // 需要鉴权，显示输入框
          if (!cancelled) setChecking(false)
        } else {
          // 未启用鉴权，直接通过
          if (!cancelled) onAuthed()
        }
      })
      .catch(() => {
        // 网络错误等，允许进入（页面会显示错误）
        if (!cancelled) onAuthed()
      })
    return () => {
      cancelled = true
    }
  }, [onAuthed])

  const submit = () => {
    if (!token.trim()) return
    try {
      localStorage.setItem('stockpulse_token', token.trim())
    } catch { /* ignore */ }
    onAuthed()
  }

  if (checking) {
    return (
      <div className="page loading pt-120">
        <div className="loader" />
        <p>正在连接…</p>
      </div>
    )
  }

  return (
    <div className="page maxw-420 pt-120">
      <div className="panel">
        <h3 className="panel-title">🔒 访问口令</h3>
        <p className="muted text-md mb-3">
          本工具已启用访问保护，请输入访问口令后继续。
        </p>
        <input
          className="auth-input"
          type="password"
          value={token}
          placeholder="请输入访问口令"
          onChange={(e) => setToken(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && submit()}
          autoFocus
        />
        <button className="run-btn mt-3 w-full" onClick={submit}>
          进入
        </button>
      </div>
    </div>
  )
}

function App() {
  // 支持 URL 直达：?index=000001 / ?stock=600519 / ?view=report
  const params = new URLSearchParams(window.location.search)
  const v = params.get('view')
  const initView: View = v === 'report'
    ? { kind: 'report' }
    : v === 'screener'
      ? { kind: 'screener' }
      : v === 'morning'
        ? { kind: 'morning' }
        : v === 'tail'
          ? { kind: 'tail' }
          : v === 'dragon'
            ? { kind: 'dragon' }
            : v === 'rebound'
              ? { kind: 'rebound' }
              : v === 'etf'
            ? { kind: 'etf' }
            : v === 'risk'
              ? { kind: 'risk' }
              : v === 'struct'
                ? { kind: 'struct' }
                : v === 'trap'
                  ? { kind: 'trap' }
                  : v === 'knowledge'
                    ? { kind: 'knowledge' }
                    : v === 'journal'
                      ? { kind: 'journal' }
                      : v === 'stockcard'
                        ? { kind: 'stockcard' }
                        : params.get('index')
                  ? { kind: 'index', code: params.get('index')! }
                  : params.get('stock')
                    ? { kind: 'stock', code: params.get('stock')! }
                    : { kind: 'market' }
  const [view, setView] = useState<View>(initView)
  const [authed, setAuthed] = useState(false)

  // 鉴权门禁：未通过前不渲染任何业务页面
  if (!authed) {
    return <AuthGate onAuthed={() => setAuthed(true)} />
  }

  if (view.kind === 'stock') {
    return <StockPage code={view.code} onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'index') {
    return <IndexChartPage code={view.code} onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'screener') {
    return (
      <ScreenerPage
        onPick={(code) => (code ? setView({ kind: 'stock', code }) : setView({ kind: 'market' }))}
        onDragon={() => setView({ kind: 'dragon' })}
        onRebound={() => setView({ kind: 'rebound' })}
      />
    )
  }
  if (view.kind === 'alerts') {
    return <AlertPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'backtest') {
    return <BacktestPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'report') {
    return (
      <ReportPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
        onTail={() => setView({ kind: 'tail' })}
      />
    )
  }
  if (view.kind === 'watch') {
    return (
      <WatchPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'sim') {
    return (
      <SimPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'morning') {
    return (
      <MorningPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'tail') {
    return (
      <TailPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'dragon') {
    return (
      <MicroDragonPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'rebound') {
    return (
      <ReboundPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'etf') {
    return <EtfPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'risk') {
    return (
      <RiskPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'struct') {
    return (
      <MarketStructPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'trap') {
    return (
      <TrapPage
        onBack={() => setView({ kind: 'market' })}
        onPick={(code) => setView({ kind: 'stock', code })}
      />
    )
  }
  if (view.kind === 'knowledge') {
    return <KnowledgePage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'journal') {
    return <JournalPage onBack={() => setView({ kind: 'market' })} />
  }
  if (view.kind === 'stockcard') {
    return <StockCardPage onBack={() => setView({ kind: 'market' })} />
  }
  return (
    <div className="page">
      <MarketOverview
        onPick={(code) => setView({ kind: 'stock', code })}
        onIndexPick={(code) => setView({ kind: 'index', code })}
        onScreener={() => setView({ kind: 'screener' })}
        onAlerts={() => setView({ kind: 'alerts' })}
        onBacktest={() => setView({ kind: 'backtest' })}
        onReport={() => setView({ kind: 'report' })}
        onWatch={() => setView({ kind: 'watch' })}
        onSim={() => setView({ kind: 'sim' })}
        onMorning={() => setView({ kind: 'morning' })}
        onTail={() => setView({ kind: 'tail' })}
        onDragon={() => setView({ kind: 'dragon' })}
        onRebound={() => setView({ kind: 'rebound' })}
        onEtf={() => setView({ kind: 'etf' })}
        onRisk={() => setView({ kind: 'risk' })}
        onStruct={() => setView({ kind: 'struct' })}
        onTrap={() => setView({ kind: 'trap' })}
        onKnowledge={() => setView({ kind: 'knowledge' })}
        onJournal={() => setView({ kind: 'journal' })}
        onStockCard={() => setView({ kind: 'stockcard' })}
      />
      <footer className="footer">本工具仅供学习研究，不构成投资建议 · 数据来源：新浪/腾讯/东财/乐咕/百度</footer>
    </div>
  )
}

export default App

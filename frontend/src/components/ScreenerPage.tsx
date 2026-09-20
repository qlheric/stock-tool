import { useCallback, useEffect, useState } from 'react'
import { api, type IndustryInfo, type ScreenerResp, type Strategy } from '../api/client'
import { stripPrefix, useRealtimeQuotes } from '../hooks/useRealtimeQuotes'
import { SkeletonGrid } from './Skeleton'
import { EmptyState } from './EmptyState'

type Mode = 'strategy' | 'custom' | 'industry'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

/** 自定义条件选项 */
const CUSTOM_CONDITIONS: { id: string; label: string }[] = [
  { id: 'ma_bullish', label: '均线多头排列' },
  { id: 'ma_bearish', label: '均线空头排列' },
  { id: 'price_above_ma20', label: '站上MA20' },
  { id: 'macd_golden_cross', label: 'MACD金叉' },
  { id: 'macd_dead_cross', label: 'MACD死叉' },
  { id: 'kdj_golden_cross', label: 'KDJ金叉' },
  { id: 'rsi_oversold', label: 'RSI超卖(<30)' },
  { id: 'rsi_overbought', label: 'RSI超买(>70)' },
  { id: 'volume_surge', label: '放量(量比≥2)' },
  { id: 'volume_shrink', label: '缩量(量比≤0.8)' },
  { id: 'breakout_60d', label: '突破60日新高' },
  { id: 'breakout_20d', label: '突破20日新高' },
  { id: 'pullback_ma20', label: '回踩MA20(±3%)' },
  { id: 'green_candle', label: '收阳线' },
]

export default function ScreenerPage({ onPick, onDragon, onRebound }: { onPick: (code: string) => void; onDragon?: () => void; onRebound?: () => void }) {
  const [strategies, setStrategies] = useState<Strategy[]>([])
  const [activeStrategy, setActiveStrategy] = useState<string>('breakout')
  const [customConds, setCustomConds] = useState<string[]>([])
  const [result, setResult] = useState<ScreenerResp | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [mode, setMode] = useState<Mode>('strategy')
  const [showCount, setShowCount] = useState(20)
  // 扫描已耗时（秒）：用来区分「在跑」与「卡住」——计时器还在跳 = 在跑；数字冻住 = 大概率卡住。
  const [elapsed, setElapsed] = useState(0)
  // 行业精选状态
  const [industries, setIndustries] = useState<IndustryInfo[]>([])
  const [activeIndustry, setActiveIndustry] = useState('')

  useEffect(() => {
    api.strategies().then(setStrategies).catch(() => {})
    api.screenerIndustries().then(setIndustries).catch(() => {})
  }, [])

  // 盘中 2s 实时滚动：入选股票现价/涨跌跳动
  const rt = useRealtimeQuotes(result?.results.map((r) => r.symbol) ?? [])

  // 扫描计时：running 期间每秒 +1，结束归零。数字在跳 = 请求确实在跑。
  useEffect(() => {
    if (!running) {
      setElapsed(0)
      return
    }
    const t = setInterval(() => setElapsed((s) => s + 1), 1000)
    return () => clearInterval(t)
  }, [running])

  const run = useCallback(async () => {
    setRunning(true)
    setError('')
    try {
      const body =
        mode === 'custom'
          ? { conditions: customConds, limit: 50 }
          : { strategy_id: activeStrategy, limit: 50 }
      const data = await api.runScreener(body)
      setResult(data)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setRunning(false)
    }
  }, [mode, customConds, activeStrategy])

  // 行业精选：点击行业即选股（行业内"获胜潜质"条件 → 深度精选）
  const runIndustry = useCallback(async (industry: string) => {
    setRunning(true)
    setError('')
    setActiveIndustry(industry)
    try {
      const data = await api.screenerIndustry(industry, 10)
      setResult(data)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setRunning(false)
    }
  }, [])

  const toggleCond = (id: string) => {
    setCustomConds((prev) => (prev.includes(id) ? prev.filter((c) => c !== id) : [...prev, id]))
  }

  return (
    <div className="page screener-page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={() => onPick('')}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">选股器</span>
          <span className="stock-code">全市场扫描 · 指标引擎</span>
        </div>
      </header>

      {/* 微龙战法入口（明显但不突兀） */}
      {onDragon && (
        <div className="dragon-entry" onClick={onDragon} role="button" title="微龙战法 · 产业研究精选">
          <span className="dragon-entry-ico">🐉</span>
          <div className="dragon-entry-main">
            <span className="dragon-entry-title">微龙战法</span>
            <span className="dragon-entry-desc">产业研究 · 细分隐形龙头精选（30-150亿 · 财务拐点 · 博弈预期差）</span>
          </div>
          <span className="dragon-entry-go">进入 →</span>
        </div>
      )}
      {/* A杀反抽入口 */}
      {onRebound && (
        <div className="dragon-entry" onClick={onRebound} role="button" title="A杀反抽 · 妖股/龙头A字杀跌反抽">
          <span className="dragon-entry-ico">⚡</span>
          <div className="dragon-entry-main">
            <span className="dragon-entry-title">A杀反抽</span>
            <span className="dragon-entry-desc">妖股/龙头 A字杀跌反抽 · 观察池跟踪布局时机（连板≥8 · 深跌40-60% · 止跌信号）</span>
          </div>
          <span className="dragon-entry-go">进入 →</span>
        </div>
      )}

      {/* 模式切换 */}
      <div className="panel">
        <div className="screener-mode">
          <button className={`chart-tab ${mode === 'strategy' ? 'active' : ''}`} onClick={() => setMode('strategy')}>
            内置策略
          </button>
          <button className={`chart-tab ${mode === 'custom' ? 'active' : ''}`} onClick={() => setMode('custom')}>
            自定义条件
          </button>
          <button className={`chart-tab ${mode === 'industry' ? 'active' : ''}`} onClick={() => setMode('industry')}>
            行业精选
          </button>
        </div>

        {mode === 'strategy' && (
          <div className="strategy-grid">
            {strategies.map((s) => (
              <div
                key={s.id}
                className={`strategy-card ${activeStrategy === s.id ? 'active' : ''}`}
                onClick={() => setActiveStrategy(s.id)}
              >
                <div className="strategy-name">
                  {s.name}
                  {s.horizon && <span className={`hz-badge hz-${s.horizon.key} ml-2`}>{s.horizon.label}</span>}
                </div>
                <div className="strategy-desc">{s.desc}</div>
                <div className="strategy-conds">{s.conditions.join(' + ')}</div>
                {s.horizon && <div className="hz-advice">{s.horizon.advice}</div>}
              </div>
            ))}
          </div>
        )}

        {mode === 'custom' && (
          <div className="cond-grid">
            {CUSTOM_CONDITIONS.map((c) => (
              <button
                key={c.id}
                className={`cond-chip ${customConds.includes(c.id) ? 'active' : ''}`}
                onClick={() => toggleCond(c.id)}
              >
                {c.label}
              </button>
            ))}
          </div>
        )}

        {mode === 'industry' && (
          <div className="industry-panel">
            <div className="hint muted mb-2">
              🎯 按行业分类选股：点击行业 → 行业内按<b>获胜潜质</b>精选（均线多头 / 站上MA20 / MACD金叉 / 突破60日新高 / 回踩低吸 / 放量确认，≥2条命中进初选，再经六维信号+趋势共振深度精选）。<b>拒绝追高炒作</b>（涨停/连板/高换手），符合"少亏 &gt; 选股"。<span className="hz-badge hz-mid" style={{ marginLeft: 6 }}>波段/中线</span>
            </div>
            <div className="industry-grid">
              {industries.slice(0, 48).map((ind) => (
                <button
                  key={ind.industry}
                  className={`industry-chip ${activeIndustry === ind.industry ? 'active' : ''}`}
                  onClick={() => runIndustry(ind.industry)}
                  title={`${ind.industry} · ${ind.count} 只有效成分股`}
                >
                  <span className="industry-name">{ind.industry}</span>
                  <span className="industry-count">{ind.count}</span>
                </button>
              ))}
            </div>
            {industries.length === 0 && <p className="muted">行业数据加载中…</p>}
          </div>
        )}

        <div className="screener-actions">
          {mode !== 'industry' && (
            <button className="run-btn" onClick={run} disabled={running || (mode === 'custom' && customConds.length === 0)}>
              {running ? `扫描中… ${elapsed}s` : '开始选股'}
            </button>
          )}
          {result && (
            <span className="stat-time">
              {mode === 'industry'
                ? `行业 ${result.scanned} 只 · 潜质命中 ${result.preliminary_count ?? 0} → 精选 ${result.total} 只 · ${result.ts.slice(11, 19)}`
                : `扫描 ${result.scanned} 只 · 命中 ${result.total} 只 · ${result.ts.slice(11, 19)}`}
            </span>
          )}
        </div>
      </div>

      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 运行中：骨架屏占位 */}
      {running && <SkeletonGrid count={4} />}

      {/* 未运行：空态引导 */}
      {!running && !result && (
        <div className="panel">
          <EmptyState
            icon="🔍"
            title="选择策略开始选股"
            desc="选择内置策略或自定义条件，点击「开始扫描」全市场选股。首次实算约 12-45 秒（含基本面因子的策略偏慢）；当日已算过的策略直接返回缓存，秒回。"
          />
        </div>
      )}

      {/* 运行完成但无命中：宁缺毋滥空态 */}
      {!running && result && result.results.length === 0 && (
        <div className="panel">
          <EmptyState
            icon="🎯"
            title="本次无符合条件的股票"
            desc="宁缺毋滥：当前条件下无标的命中，可放宽条件或切换策略后重试"
          />
        </div>
      )}

      {/* 结果 */}
      {result && result.results.length > 0 && (
        <div className="panel">
          <h3 className="panel-title">
            {result.strategy} · 精选结果（{result.results.length}）
            {result.preliminary_count ? <span className="muted text-sm ml-2">初选 {result.preliminary_count} 只 → 深度精选</span> : null}
          </h3>          <div className="screen-result-list">
            {result.results.slice(0, showCount).map((r) => {
              const live = rt[stripPrefix(r.symbol)]
              const close = live?.close ?? r.close
              const pct = live?.pct_chg ?? r.pct_chg
              return (
              <div
                key={r.ts_code || r.symbol}
                className="screen-result-item"
                onClick={() => onPick(r.symbol)}
                style={{ cursor: 'pointer' }}
              >
                {/* 左：代码+名称+板块 */}
                <div className="sr-left">
                  <div className="sr-name-row">
                    <span className="sr-name">{r.name}</span>
                    <span className="sr-code">{r.symbol}</span>
                    {(r.board || r.industry) && <span className="sr-board">{r.board || r.industry}</span>}
                  </div>
                  <div className="sr-trend">
                    {r.trend_label && <span className="sr-trend-label">{r.trend_label}</span>}
                    {r.confidence && <span className="sr-conf">{r.confidence}置信</span>}
                  </div>
                </div>
                {/* 中：当日涨跌 */}
                <div className="sr-quote">
                  <span className={`sr-price ${cls(pct)}`}>{fmt(close)}</span>
                  <span className={`sr-pct ${cls(pct)}`}>
                    {pct != null && pct > 0 ? '+' : ''}
                    {fmt(pct)}%
                  </span>
                  <span className="sr-quote-label">今日</span>
                </div>
                {/* 右：方向 + 精选分 */}
                <div className="sr-score">
                  <span className={`sr-dir ${r.direction === 'buy' ? 'up' : r.direction === 'sell' ? 'down' : 'flat'}`}>
                    {r.direction === 'buy' ? '买入' : r.direction === 'sell' ? '卖出' : '观望'}
                  </span>
                  <span className="sr-refine">{r.refine_score ?? '--'}</span>
                  <span className="sr-score-label">精选分</span>
                </div>
                {/* 理由单独一行（不拥挤） */}
                {(r.reasons || []).length > 0 && (
                  <div className="sr-reasons">
                    {(r.reasons || []).slice(0, 3).map((reason, i) => (
                      <span className="sr-reason" key={i}>▸ {reason}</span>
                    ))}
                  </div>
                )}
                {/* 为什么选它 + 为什么能涨 */}
                {(r.why_pick || []).length > 0 && (
                  <div className="sr-why">
                    {(r.why_pick || []).map((w, i) => (
                      <div className="sr-why-item" key={i}>↑ {w}</div>
                    ))}
                  </div>
                )}
              </div>
              )
            })}
          </div>
          {result.results.length > showCount && (
            <button
              className="run-btn w-full mt-3 pad-9-0 text-md" style={{ background: 'transparent', color: 'var(--accent)', border: '1px solid var(--card-border-hover)' }}
              onClick={() => setShowCount((c) => c + 20)}
            >
              加载更多（已显示 {Math.min(showCount, result.results.length)} / {result.results.length}）
            </button>
          )}
          <div className="hint muted">点击任意结果行进入个股分析</div>
        </div>
      )}
    </div>
  )
}

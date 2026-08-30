import { useEffect, useState } from 'react'
import { api, type ReboundItem, type ReboundResult } from '../api/client'

function fmt(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function clsNum(v: number | null | undefined): string {
  if (v === null || v === undefined) return 'flat'
  return v > 0 ? 'up' : 'down'
}

const STATUS_META: Record<string, { label: string; cls: string; icon: string }> = {
  ready: { label: '可布局', cls: 'rb-ready', icon: '🟢' },
  crash: { label: '急跌完成·待止跌', cls: 'rb-crash', icon: '🟠' },
  deep: { label: '深跌中', cls: 'rb-deep', icon: '🔵' },
  main_up: { label: '主升结束·待深跌', cls: 'rb-mainup', icon: '⚪' },
}

export default function ReboundPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [result, setResult] = useState<ReboundResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [showAll, setShowAll] = useState(false)

  useEffect(() => {
    let cancelled = false
    api
      .reboundScreen(20)
      .then((r) => !cancelled && setResult(r))
      .catch((e: unknown) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [])

  const watchPool = result?.watch_pool || []
  const triggers = result?.today_triggers || []
  const newAdded = result?.new_added || []
  // 展示优先级：可布局 > 急跌完成 > 深跌 > 主升结束（showAll 时展示全部）
  const order: Record<string, number> = { ready: 0, crash: 1, deep: 2, main_up: 3 }
  const stOf = (w: ReboundItem): string => w.status ?? 'main_up'
  const sortedPool = [...watchPool].sort((a, b) => (order[stOf(a)] ?? 9) - (order[stOf(b)] ?? 9))
  const displayPool = showAll ? sortedPool : sortedPool.filter((w) => (order[stOf(w)] ?? 9) <= 1)
  const newSymbols = new Set(newAdded.map((n) => n.symbol))

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title dragon-title">
          <span className="dragon-badge">⚡</span>
          <span className="stock-name dragon-name">A杀反抽</span>
          <span className="stock-code">妖股/龙头 A字杀跌后的反抽博弈</span>
        </div>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
          <span className="hz-badge hz-short">短线</span>
          <span className="status-pill dragon-pill">⚡ 观察池</span>
        </div>
      </header>

      {loading && (
        <div className="page loading" style={{ padding: 0 }}>
          <div className="loader" />
          <p>A杀反抽分析中（观察池扫描 + 时机检测）…</p>
        </div>
      )}

      {error && !loading && <div className="error-banner">⚠ {error}</div>}

      {/* 非交易日提示 */}
      {result?.is_trade_day === false && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <h3 className="panel-title">A杀反抽 · {result.date}</h3>
          <p className="muted" style={{ padding: 10 }}>
            📅 今日非交易日（周末/节假日），不产生新数据。观察池保留，下一交易日继续跟踪。
          </p>
        </div>
      )}

      {/* 未到生成时间提示 */}
      {result?.status === 'pending' && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <h3 className="panel-title">A杀反抽 · {result.date}</h3>
          <p className="muted" style={{ padding: 10 }}>
            ⏰ 今日为交易日，但扫描数据尚未就绪（{result.available_time || '9:25'} 前快照为上一交易日数据）。观察池保留，请在 {result.available_time || '9:25'} 后刷新查看最新时机。
          </p>
        </div>
      )}

      {result && !loading && (
        <>
          {/* 战法逻辑说明 */}
          <div className="panel dragon-method" style={{ marginBottom: 16 }}>
            <h3 className="panel-title">⚡ 战法逻辑 · 观察池模式</h3>
            <div className="dragon-steps">
              <span>① 主升认证：近60日连板≥8板或10日涨幅≥150%（含涨停池佐证）</span>
              <span>② 入观察池：过去/现在满足条件的妖股龙头持续跟踪</span>
              <span>③ 深跌确认：跌破最后3涨停实体低点 + 回撤≥40%</span>
              <span>④ 急跌加速：回撤-40%~-60%，急跌段≤15日</span>
              <span>⑤ 布局时机：止跌K线 + RSI超卖上穿35 + 放量≥50% → 可布局</span>
            </div>
            <div className="dragon-warn muted" style={{ marginTop: 8 }}>
              ⚡ 最终目的：①观察已满足条件的股票（如 一鸣食品）下一次可布局的节点；②新满足条件的股票自动划入观察池。只做第一次反抽，持仓≤5日，破位即止损，不加仓不博弈新高。
            </div>
          </div>

          {/* 概览 */}
          <div className="panel" style={{ marginBottom: 16 }}>
            <h3 className="panel-title">今日扫描 · {result.date} {result.generated_at.slice(11, 19)}</h3>
            <div className="bt-stats">
              <div className="bt-stat">
                <span className="bt-label">观察池</span>
                <span className="bt-value">{watchPool.length} 只</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">新入池</span>
                <span className="bt-value up">{newAdded.length} 只</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">今日可布局</span>
                <span className="bt-value up">{triggers.length} 只</span>
              </div>
            </div>
          </div>

          {/* 今日可布局 */}
          {triggers.length > 0 && (
            <div className="panel" style={{ marginBottom: 16, borderColor: '#7dffb0' }}>
              <h3 className="panel-title">🟢 今日可布局（{triggers.length}）—— 买点已触发</h3>
              <div className="dragon-list">
                {triggers.map((d, idx) => (
                  <ReboundCard key={d.symbol} d={d} rank={idx + 1} onPick={onPick} isTrigger />
                ))}
              </div>
            </div>
          )}

          {/* 新入池 */}
          {newAdded.length > 0 && (
            <div className="panel" style={{ marginBottom: 16 }}>
              <h3 className="panel-title">✨ 新入池（{newAdded.length}）—— 今日新满足主升认证</h3>
              <div className="dragon-list">
                {newAdded.slice(0, 5).map((d, idx) => (
                  <ReboundCard key={d.symbol} d={d} rank={idx + 1} onPick={onPick} isNew />
                ))}
              </div>
            </div>
          )}

          {/* 观察池（等待中） */}
          <div className="panel" style={{ marginBottom: 16 }}>
            <h3 className="panel-title">
              观察池 · 等待时机（{displayPool.length}）
              {watchPool.length > 0 && (
                <button className="mini-btn" style={{ marginLeft: 8 }} onClick={() => setShowAll(!showAll)}>
                  {showAll ? '只看可布局' : '显示全部'}
                </button>
              )}
            </h3>
            {displayPool.length === 0 ? (
              <p className="muted">暂无待布局标的 —— 已满足主升认证的妖股龙头将自动进入观察池持续跟踪。</p>
            ) : (
              <div className="dragon-list">
                {displayPool.map((d, idx) => (
                  <ReboundCard key={d.symbol} d={d} rank={idx + 1} onPick={onPick} isNew={newSymbols.has(d.symbol)} />
                ))}
              </div>
            )}
          </div>

          {/* 独立进化：时机优化 */}
          {result.skills && result.skills.length > 0 && (
            <div className="panel" style={{ marginBottom: 16 }}>
              <h3 className="panel-title">🧬 独立进化 · 布局时机优化（选股认证策略不变）</h3>
              <div className="screener-table">
                <div className="srow thead">
                  <span>回撤档</span>
                  <span>RSI</span>
                  <span>量比</span>
                  <span>样本</span>
                  <span>3日胜率</span>
                  <span>5日胜率</span>
                  <span>5日均收益</span>
                  <span>状态</span>
                </div>
                {result.skills.slice(0, 15).map((s, i) => (
                  <div className="srow" key={i} title={s.description}>
                    <span className="sname">{s.band}%</span>
                    <span className="muted">{s.rsi_bucket}</span>
                    <span className="muted">{s.vr_bucket}</span>
                    <span className="muted">{s.sample_count}</span>
                    <span className={clsNum((s.win_3d ?? 0) - 50)}>{fmt(s.win_3d)}%</span>
                    <span className={clsNum((s.win_5d ?? 0) - 50)}>{fmt(s.win_5d)}%</span>
                    <span className={clsNum(s.avg_5d)}>{fmt(s.avg_5d)}%</span>
                    <span>
                      <span className={`evo-status evo-${s.status}`}>{s.status}</span>
                    </span>
                  </div>
                ))}
              </div>
              <div className="hint muted" style={{ marginTop: 8 }}>
                🧬 进化只优化"进入时机"（回撤档位 × RSI × 量比组合的胜率提炼），主升认证等选股条件不做本质改变。样本≥10 且 3日胜率≥55% → 强化（优先按此时机布局）。
              </div>
            </div>
          )}

          {/* 胜率统计 */}
          {result.stats && (
            <div className="panel" style={{ marginBottom: 16 }}>
              <h3 className="panel-title">反抽胜率验证（近 120 日，持续积累中）</h3>
              {result.stats.samples === 0 ? (
                <p className="muted">暂无回填样本 —— 每次"可布局"自动记录，之后统计真实反抽胜率。</p>
              ) : (
                <>
                  <div className="bt-stats" style={{ marginBottom: 10 }}>
                    <div className="bt-stat">
                      <span className="bt-label">样本</span>
                      <span className="bt-value">{result.stats.overall?.samples}</span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">次日胜率</span>
                      <span className={`bt-value ${(result.stats.overall?.win_1d ?? 0) >= 50 ? 'up' : 'down'}`}>{fmt(result.stats.overall?.win_1d)}%</span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">3日胜率</span>
                      <span className={`bt-value ${(result.stats.overall?.win_3d ?? 0) >= 50 ? 'up' : 'down'}`}>{fmt(result.stats.overall?.win_3d)}%</span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">5日胜率</span>
                      <span className={`bt-value ${(result.stats.overall?.win_5d ?? 0) >= 50 ? 'up' : 'down'}`}>{fmt(result.stats.overall?.win_5d)}%</span>
                    </div>
                  </div>
                  <div className="hint muted">📊 持续积累反抽样本，验证"深跌越狠反抽越强"假设（回撤-50~-60% 档位胜率应更高）。</div>
                </>
              )}
            </div>
          )}

          <div className="hint muted" style={{ padding: '0 4px' }}>
            ⚠ 短线反抽博弈战法，不构成投资建议。严格纪律：只做第一次反抽 · 持仓≤5日 · 3日未达10%或破买入日低点即止损 · 不加仓不博弈新高。
          </div>
        </>
      )}
    </div>
  )
}

function ReboundCard({
  d,
  rank,
  onPick,
  isTrigger,
  isNew,
}: {
  d: ReboundItem
  rank: number
  onPick: (code: string) => void
  isTrigger?: boolean
  isNew?: boolean
}) {
  const meta = STATUS_META[d.status || 'main_up'] || STATUS_META.main_up
  return (
    <div className="dragon-card" onClick={() => onPick(d.symbol)}>
      <div className="dragon-rank">{rank}</div>
      <div className="dragon-main">
        <div className="dragon-head">
          <span className="dragon-stock-name">{d.name}</span>
          <span className="dragon-code muted">{d.symbol}</span>
          {isNew && <span className="rb-new-tag">✨新入池</span>}
          {isTrigger && <span className="rb-ready-tag">🟢可布局</span>}
          <span className={`dragon-trend rb-status ${meta.cls}`}>{meta.icon} {meta.label}</span>
          {d.pattern && <span className="dragon-industry">止跌[{d.pattern}]</span>}
        </div>
        <div className="dragon-meta">
          <span>连板 <em>{d.max_limit_days}</em> 板</span>
          <span>10日 <em className="up">{fmt(d.cum10_max)}</em>%</span>
          <span>量放 <em>{fmt(d.amount_ratio)}</em> 倍</span>
          <span>回撤 <em className="down">{fmt(d.drawdown)}</em>%</span>
          <span>急跌 <em>{d.crash_count}</em>次/{d.drop_days}日</span>
          <span>RSI <em className={clsNum((d.rsi ?? 0) - 50)}>{fmt(d.rsi)}</em></span>
          <span>量比 <em className={(d.volume_ratio ?? 0) >= 1.5 ? 'up' : 'flat'}>{fmt(d.volume_ratio)}</em></span>
        </div>
        <div className="dragon-reasons">
          {d.pattern && <span className="dragon-reason">▸ 止跌形态：{d.pattern}</span>}
          {d.status === 'ready' && (
            <span className="dragon-reason">▸ 买点触发：RSI 超卖上穿 + 量能确认，可布局（首次反抽）</span>
          )}
          <span className="dragon-reason">▸ 峰值 {fmt(d.peak_high, 2)}</span>
          {(d.reasons as unknown as { consec?: number; cum10?: number; amount_ratio?: number }) && (
            <span className="dragon-reason">▸ 观察池 · 等待反抽节点</span>
          )}
        </div>
        <div className="dragon-actions">
          <span className="dragon-risk-item" style={{ marginTop: 0 }}>
            🎯 目标 <b>{fmt(d.target_price, 2)}</b> · 止损 <b>{fmt(d.stop_price, 2)}</b> · 持仓≤5日 · 3日未达10%即走
          </span>
        </div>
      </div>
      <div className="dragon-score-wrap">
        <div className="dragon-score">{d.status === 'ready' ? '✓' : fmt(d.rsi, 0)}</div>
        <div className="dragon-score-label">{d.status === 'ready' ? '可布局' : 'RSI'}</div>
      </div>
    </div>
  )
}

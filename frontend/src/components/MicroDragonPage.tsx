import { useEffect, useState } from 'react'
import { api, type MicroDragonItem, type MicroDragonResult } from '../api/client'

function fmt(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

export default function MicroDragonPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [result, setResult] = useState<MicroDragonResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    api
      .microDragon(10)
      .then((r) => !cancelled && setResult(r))
      .catch((e: unknown) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title dragon-title">
          <span className="dragon-badge">🐉</span>
          <span className="stock-name dragon-name">微龙战法</span>
          <span className="stock-code">产业研究 · 细分隐形龙头精选</span>
        </div>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
          <span className="hz-badge hz-long">长线</span>
          <span className="status-pill dragon-pill">🔬 产业研究</span>
        </div>
      </header>

      {loading && (
        <div className="page loading" style={{ padding: 0 }}>
          <div className="loader" />
          <p>微龙战法分析中（产业视角多维筛选）…</p>
        </div>
      )}

      {error && !loading && <div className="error-banner">⚠ {error}</div>}

      {/* 非交易日提示 */}
      {result?.is_trade_day === false && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <h3 className="panel-title">微龙战法 · {result.date}</h3>
          <p className="muted" style={{ padding: 10 }}>
            📅 今日非交易日（周末/节假日），不产生选股数据。下一交易日自动扫描。
          </p>
        </div>
      )}

      {/* 未到生成时间提示 */}
      {result?.status === 'pending' && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <h3 className="panel-title">微龙战法 · {result.date}</h3>
          <p className="muted" style={{ padding: 10 }}>
            ⏰ 今日为交易日，但扫描数据尚未就绪（{result.available_time || '9:25'} 前快照为上一交易日数据）。请在 {result.available_time || '9:25'} 后刷新查看。
          </p>
        </div>
      )}

      {result && !loading && (
        <>
          {/* 方法论说明 */}
          <div className="panel dragon-method" style={{ marginBottom: 16 }}>
            <h3 className="panel-title">🐉 战法逻辑</h3>
            <div className="dragon-steps">
              <span>① BOM 拆解锁瓶颈环节</span>
              <span>② 市值 30-150 亿隐形龙头</span>
              <span>③ 财务拐点确认（毛利率/ROE/利润加速）</span>
              <span>④ 低关注度（量比/涨幅过滤）</span>
              <span>⑤ 利空三维梳理 + 6月验证指标</span>
            </div>
            <div className="dragon-warn muted" style={{ marginTop: 8 }}>
              ⚡ 核心：成本优势明显 + 逻辑存在失效风险（博弈预期差）。验证指标不及预期即清仓。
            </div>
          </div>

          {/* 概览 */}
          <div className="panel" style={{ marginBottom: 16 }}>
            <h3 className="panel-title">今日扫描 · {result.date} {result.generated_at.slice(11, 19)}</h3>
            <div className="bt-stats">
              <div className="bt-stat">
                <span className="bt-label">扫描股票</span>
                <span className="bt-value">{result.scanned}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">市值漏斗</span>
                <span className="bt-value">{result.mv_funnel}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">入选微龙</span>
                <span className="bt-value up">{result.results.length} 只</span>
              </div>
            </div>
          </div>

          {/* 胜率验证（按财务拐点分组） */}
          {result.stats && (
            <div className="panel" style={{ marginBottom: 16 }}>
              <h3 className="panel-title">胜率验证（近 90 日，持续积累中）</h3>
              {result.stats.samples === 0 ? (
                <p className="muted">暂无回填样本 —— 每日选股自动记录，之后自动统计真实胜率。</p>
              ) : (
                <>
                  <div className="bt-stats" style={{ marginBottom: 10 }}>
                    <div className="bt-stat">
                      <span className="bt-label">回填样本</span>
                      <span className="bt-value">{result.stats.overall?.samples}</span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">次日胜率</span>
                      <span className={`bt-value ${(result.stats.overall?.win_1d ?? 0) >= 50 ? 'up' : 'down'}`}>
                        {fmt(result.stats.overall?.win_1d)}%
                      </span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">3日胜率</span>
                      <span className={`bt-value ${(result.stats.overall?.win_3d ?? 0) >= 50 ? 'up' : 'down'}`}>
                        {fmt(result.stats.overall?.win_3d)}%
                      </span>
                    </div>
                    <div className="bt-stat">
                      <span className="bt-label">5日胜率</span>
                      <span className={`bt-value ${(result.stats.overall?.win_5d ?? 0) >= 50 ? 'up' : 'down'}`}>
                        {fmt(result.stats.overall?.win_5d)}%
                      </span>
                    </div>
                  </div>
                  {result.stats.by_trend.length > 0 && (
                    <div className="screener-table">
                      <div className="srow thead">
                        <span>财务拐点</span>
                        <span>样本</span>
                        <span>1日胜率</span>
                        <span>3日胜率</span>
                        <span>5日胜率</span>
                        <span>5日均收益</span>
                      </div>
                      {result.stats.by_trend.map((t) => (
                        <div className="srow" key={t.trend}>
                          <span className="sname">{t.trend}</span>
                          <span className="muted">{t.samples}</span>
                          <span className={t.win_1d != null && t.win_1d >= 50 ? 'up' : 'down'}>{fmt(t.win_1d)}%</span>
                          <span className={t.win_3d != null && t.win_3d >= 50 ? 'up' : 'down'}>{fmt(t.win_3d)}%</span>
                          <span className={t.win_5d != null && t.win_5d >= 50 ? 'up' : 'down'}>{fmt(t.win_5d)}%</span>
                          <span className={t.avg_5d != null && t.avg_5d >= 0 ? 'up' : 'down'}>{fmt(t.avg_5d)}%</span>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="hint muted" style={{ marginTop: 8 }}>
                    📊 验证"财务拐点"逻辑：上行拐点组的胜率应显著高于平淡组，否则拐点检测需要加强。
                  </div>
                </>
              )}
            </div>
          )}

          {/* 结果列表 */}
          <div className="panel">
            <h3 className="panel-title">微龙精选（{result.results.length}）</h3>
            {result.results.length === 0 ? (
              <p className="muted">今日无符合微龙标准的个股 —— 隐形龙头稀缺，宁缺毋滥。</p>
            ) : (
              <div className="dragon-list">
                {result.results.map((d, idx) => (
                  <DragonCard key={d.symbol} d={d} rank={idx + 1} onPick={onPick} />
                ))}
              </div>
            )}
            <div className="hint muted" style={{ marginTop: 12 }}>
              ⚠ 产业研究推断，不构成投资建议。利空与验证清单需结合公司公告与调研人工跟踪。
            </div>
          </div>
        </>
      )}
    </div>
  )
}

function DragonCard({ d, rank, onPick }: { d: MicroDragonItem; rank: number; onPick: (code: string) => void }) {
  const [open, setOpen] = useState(false)
  const trendCls = d.margin_trend === '上行拐点' ? 'dragon-inflect' : d.margin_trend === '待确认' ? 'dragon-watch' : 'dragon-flat'
  return (
    <div className="dragon-card" onClick={() => onPick(d.symbol)}>
      <div className="dragon-rank">{rank}</div>
      <div className="dragon-main">
        <div className="dragon-head">
          <span className="dragon-stock-name">{d.name}</span>
          <span className="dragon-code muted">{d.symbol}</span>
          {d.industry && <span className="dragon-industry">{d.industry}</span>}
          <span className={`dragon-trend ${trendCls}`}>{d.margin_trend}</span>
          <span className="dragon-gamble">博弈预期差</span>
        </div>
        <div className="dragon-meta">
          <span>市值 <em>{fmt(d.total_mv)}</em> 亿</span>
          <span>ROE <em>{fmt(d.fin?.roe)}</em>%</span>
          <span>毛利率 <em>{fmt(d.fin?.gross_margin)}</em>%</span>
          <span>利润增速 <em className={clsNum(d.fin?.profit_yoy)}>{fmt(d.fin?.profit_yoy)}</em>%</span>
          <span>营收 <em className={clsNum(d.fin?.revenue_yoy)}>{fmt(d.fin?.revenue_yoy)}</em>%</span>
        </div>
        <div className="dragon-reasons">
          {(d.reasons || []).map((r, i) => (
            <span className="dragon-reason" key={i}>▸ {r}</span>
          ))}
        </div>
        <div className="dragon-actions">
          <button
            className="mini-btn"
            onClick={(e) => {
              e.stopPropagation()
              setOpen(!open)
            }}
          >
            {open ? '收起' : '利空与验证清单'}
          </button>
        </div>
        {open && (
          <div className="dragon-detail" onClick={(e) => e.stopPropagation()}>
            <div className="dragon-risks">
              <div className="dragon-detail-title">⚠ 利空风险三维梳理</div>
              {(d.risk_points || []).map((r, i) => (
                <div className="dragon-risk-item" key={i}>{r}</div>
              ))}
            </div>
            <div className="dragon-verify">
              <div className="dragon-detail-title">✓ 6个月核心验证指标（不及预期即清仓）</div>
              {(d.verify_list || []).map((v, i) => (
                <div className="dragon-verify-item" key={i}>{v}</div>
              ))}
            </div>
          </div>
        )}
      </div>
      <div className="dragon-score-wrap">
        <div className="dragon-score">{fmt(d.score, 0)}</div>
        <div className="dragon-score-label">微龙分</div>
      </div>
    </div>
  )
}

function clsNum(v: number | null | undefined): string {
  if (v === null || v === undefined) return 'flat'
  return v > 0 ? 'up' : 'down'
}

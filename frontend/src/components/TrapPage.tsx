import { useCallback, useEffect, useState } from 'react'
import {
  api,
  type TrapFinanceData,
  type TrapPledgeData,
  type TrapUnlockData,
} from '../api/client'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

type Tab = 'finance' | 'unlock' | 'pledge'

const RISK_CLS: Record<string, string> = {
  高风险: 'fail',
  中风险: 'decay',
  低风险: 'normal',
  极高风险: 'fail',
}

/* ---------------- 财务暴雷 ---------------- */

function FinanceTab({ onPick }: { onPick: (code: string) => void }) {
  const [data, setData] = useState<TrapFinanceData | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setData(await api.trapFinance(30))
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
        <div className="panel">
          <div className="panel-title-row">
            <h3 className="panel-title">财务暴雷扫描（中风险及以上）</h3>
            <span className="muted text-base">全市场扫描 {data.total_scanned} 只 · 已展示 {data.risky.length} 只（风险分 Top，全量命中清单见完整扫描）</span>
          </div>
          <p className="risk-note mt-0">
            信号：营收/毛利/净利连续下滑、ROE 恶化、负债率&gt;70%、经营现金流由正转负、应收/存货异常。仅基于已采集财务指标，仅供参考。
          </p>
          <div className="screener-table">
            <div className="srow thead gcol-110-80-1fr">
              <span>股票</span>
              <span>风险</span>
              <span>命中信号</span>
            </div>
            {data.risky.length === 0 && <p className="muted p-2">暂无中高风险个股</p>}
            {data.risky.map((r) => (
              <div className="srow gcol-110-80-1fr clickable" key={r.symbol} onClick={() => onPick(r.symbol)}>
                <span className="sname">{r.name}<span className="muted text-xs"> {r.symbol}</span></span>
                <span className={`strategy-monitor ${RISK_CLS[r.risk_level] || 'normal'} mt-0 pad-2-6 text-center`}>
                  {r.risk_level} {r.risk_score}
                </span>
                <span className="muted text-sm ws-normal">
                  {r.signals.map((s) => s.name).join('、')}
                </span>
              </div>
            ))}
          </div>
          {data.risky.length > 0 && (
            <div className="plan-verdict warn mt-3">
              <strong>排雷清单</strong>：命中信号的个股建议在买入前逐一核查最新财报原文（{data.risky.slice(0, 5).map((r) => r.name).join('、')} 等）。
            </div>
          )}
        </div>
      )}
    </>
  )
}

/* ---------------- 限售解禁 ---------------- */

function UnlockTab({ onPick }: { onPick: (code: string) => void }) {
  const [data, setData] = useState<TrapUnlockData | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setData(await api.trapUnlock(30))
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
          <div className="panel panel-spaced">
            <h3 className="panel-title">未来 30 天解禁概况</h3>
            <div className="bt-stats">
              <div className="bt-stat">
                <span className="bt-label">解禁批次</span>
                <span className="bt-value">{data.total}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">高冲击（≥5%）</span>
                <span className="bt-value up">{data.high_count}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">中冲击（3-5%）</span>
                <span className="bt-value">{data.mid_count}</span>
              </div>
            </div>
            <p className="risk-note mb-0">解禁≠必然下跌，但高比例解禁常伴随抛压。持股个股临近解禁日建议提前复核。</p>
          </div>
          <div className="panel">
            <h3 className="panel-title">解禁日历（按占总股本比排序）</h3>
            <div className="screener-table">
              <div className="srow thead gcol-100-100-70-1fr-90">
                <span>解禁日</span>
                <span>股票</span>
                <span>占比</span>
                <span>类型</span>
                <span>冲击</span>
              </div>
              {data.top.length === 0 && <p className="muted p-2">未来 30 天无解禁</p>}
              {data.top.map((u, i) => (
                <div className="srow gcol-100-100-70-1fr-90 clickable" key={`${u.symbol}-${u.free_date}-${i}`} onClick={() => onPick(u.symbol)}>
                  <span className="muted">{u.free_date}</span>
                  <span className="sname">{u.name}</span>
                  <span className={cls(u.ratio != null && u.ratio >= 5 ? u.ratio : 0)}>{fmt(u.ratio)}%</span>
                  <span className="muted text-sm ws-normal">{u.free_type || '—'}</span>
                  <span className={`strategy-monitor ${u.risk === '高冲击' ? 'fail' : u.risk === '中冲击' ? 'decay' : 'normal'} mt-0 pad-2-6 text-center`}>
                    {u.risk}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </>
  )
}

/* ---------------- 股权质押 ---------------- */

function PledgeTab({ onPick }: { onPick: (code: string) => void }) {
  const [data, setData] = useState<TrapPledgeData | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setData(await api.trapPledge())
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const latest = data?.profile.latest as Record<string, unknown> | null | undefined
  return (
    <>
      {error && <div className="error-banner">⚠ {error}</div>}
      {!data ? (
        <div className="loading"><div className="loader" /></div>
      ) : (
        <>
          <div className="panel panel-spaced">
            <h3 className="panel-title">
              市场质押概况
              {data.as_of
                ? <span className="muted text-sm"> · 数据时点 {data.as_of}{data.stale_days != null ? `（滞后 ${data.stale_days} 天）` : ''}</span>
                : <span className="muted text-sm"> · 数据时点未知</span>}
            </h3>
            {data.stale === true && (
              <p className="risk-note stale-warn mb-0">⚠ 上游快照未更新，比例可能不代表当前。</p>
            )}
            <div className="bt-stats">
              <div className="bt-stat">
                <span className="bt-label">A股质押总比例</span>
                <span className="bt-value">{latest && latest.total_ratio != null ? `${fmt(Number(latest.total_ratio))}%` : '--'}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">质押公司数</span>
                <span className="bt-value">{latest && latest.company_count != null ? String(latest.company_count) : '--'}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">高质押个股（≥30%）</span>
                <span className="bt-value up">{data.high_count}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">中质押（20-30%）</span>
                <span className="bt-value">{data.mid_count}</span>
              </div>
            </div>
            <p className="risk-note mb-0">大股东高质押（≥30%）在股价下跌时易触发平仓线形成踩踏；质押比例数据来源：东财。</p>
          </div>
          <div className="panel">
            <h3 className="panel-title">
              高质押个股榜
              {latest && typeof latest.trade_date === 'string' && latest.trade_date
                ? <span className="muted text-sm"> · 快照时点 {latest.trade_date}（个股质押快照可能滞后，非实时）</span>
                : <span className="muted text-sm"> · 快照时点未知</span>}
            </h3>
            <div className="screener-table">
              <div className="srow thead gcol-100-90-70-1fr-70">
                <span>股票</span>
                <span>质押比例</span>
                <span>质押市值(万)</span>
                <span>行业</span>
                <span>近1年</span>
              </div>
              {data.top.length === 0 && <p className="muted p-2">暂无质押数据</p>}
              {data.top.map((p, i) => (
                <div className="srow gcol-100-90-70-1fr-70 clickable" key={`${p.symbol}-${i}`} onClick={() => onPick(p.symbol)}>
                  <span className="sname">{p.name}<span className="muted text-xs"> {p.symbol}</span></span>
                  <span className={cls(p.pledge_ratio != null && p.pledge_ratio >= 30 ? p.pledge_ratio : 0)}>{fmt(p.pledge_ratio)}%</span>
                  <span>{p.pledge_mv != null ? fmt(p.pledge_mv, 0) : '--'}</span>
                  <span className="muted text-sm ws-normal">{p.industry || '—'}</span>
                  <span className={cls(p.pct_1y)}>{p.pct_1y != null && p.pct_1y > 0 ? '+' : ''}{fmt(p.pct_1y)}%</span>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </>
  )
}

/* ---------------- 页面外壳 ---------------- */

export default function TrapPage({ onBack, onPick }: { onBack: () => void; onPick: (code: string) => void }) {
  const [tab, setTab] = useState<Tab>('finance')

  const tabs: [Tab, string][] = [
    ['finance', '财务暴雷'],
    ['unlock', '解禁提醒'],
    ['pledge', '质押风险'],
  ]

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">个股排雷</span>
          <span className="stock-code">P2 · 买前扫雷：财务暴雷 / 限售解禁 / 股权质押</span>
        </div>
      </header>

      <div className="cat-tabs mb-4">
        {tabs.map(([k, label]) => (
          <button key={k} className={`cat-tab ${tab === k ? 'active' : ''}`} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </div>

      {tab === 'finance' && <FinanceTab onPick={onPick} />}
      {tab === 'unlock' && <UnlockTab onPick={onPick} />}
      {tab === 'pledge' && <PledgeTab onPick={onPick} />}
    </div>
  )
}

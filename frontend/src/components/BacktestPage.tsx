import { useState } from 'react'
import { api, type BacktestResult } from '../api/client'

const CONDITIONS = [
  { id: 'ma_bullish', label: '均线多头' },
  { id: 'price_above_ma20', label: '站上MA20' },
  { id: 'macd_golden_cross', label: 'MACD金叉' },
  { id: 'kdj_golden_cross', label: 'KDJ金叉' },
  { id: 'rsi_oversold', label: 'RSI超卖' },
  { id: 'volume_surge', label: '放量' },
  { id: 'breakout_60d', label: '突破60日新高' },
]

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

export default function BacktestPage({ onBack }: { onBack: () => void }) {
  const [code, setCode] = useState('000001')
  const [start, setStart] = useState('2024-01-01')
  const [end, setEnd] = useState('')
  const [stopLoss, setStopLoss] = useState(8)
  const [holdDays, setHoldDays] = useState(20)
  const [conds, setConds] = useState<string[]>(['ma_bullish'])
  const [result, setResult] = useState<BacktestResult | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')

  const toggleCond = (id: string) => {
    setConds((prev) => (prev.includes(id) ? prev.filter((c) => c !== id) : [...prev, id]))
  }

  const run = async () => {
    if (conds.length === 0) {
      setError('请至少选择一个进场条件')
      return
    }
    setRunning(true)
    setError('')
    try {
      const r = await api.runBacktest({
        code,
        conditions: conds,
        start_date: start || undefined,
        end_date: end || undefined,
        stop_loss: stopLoss / 100,
        max_hold_days: holdDays,
      })
      setResult(r)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setRunning(false)
    }
  }

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">策略回测</span>
          <span className="stock-code">历史信号模拟 · 手续费0.1%</span>
        </div>
      </header>

      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 参数区 */}
      <div className="panel panel-spaced">
        <h3 className="panel-title">回测参数</h3>
        <div className="form-grid">
          <label>
            股票代码
            <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="如 000001" />
          </label>
          <label>
            开始日期
            <input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
          </label>
          <label>
            结束日期（留空=最新）
            <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
          </label>
          <label>
            止损 %（默认8）
            <input type="number" value={stopLoss} onChange={(e) => setStopLoss(parseFloat(e.target.value) || 8)} />
          </label>
          <label>
            最长持有天数
            <input type="number" value={holdDays} onChange={(e) => setHoldDays(parseInt(e.target.value) || 20)} />
          </label>
        </div>

        <h3 className="panel-title mt-3">进场条件（全部满足时买入）</h3>
        <div className="cond-grid">
          {CONDITIONS.map((c) => (
            <button
              key={c.id}
              className={`cond-chip ${conds.includes(c.id) ? 'active' : ''}`}
              onClick={() => toggleCond(c.id)}
            >
              {c.label}
            </button>
          ))}
        </div>

        <div className="screener-actions">
          <button className="run-btn" onClick={run} disabled={running}>
            {running ? '回测中…' : '运行回测'}
          </button>
        </div>
      </div>

      {/* 结果 */}
      {result && (
        <>
          <div className="panel panel-spaced">
            <h3 className="panel-title">
              {result.name} · {result.stats.period}
            </h3>
            <div className="bt-stats">
              <div className="bt-stat">
                <span className="bt-label">总收益</span>
                <span className={`bt-value ${result.stats.total_return >= 0 ? 'up' : 'down'}`}>
                  {result.stats.total_return >= 0 ? '+' : ''}
                  {fmt(result.stats.total_return)}%
                </span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">年化</span>
                <span className={`bt-value ${result.stats.annualized >= 0 ? 'up' : 'down'}`}>
                  {fmt(result.stats.annualized)}%
                </span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">交易次数</span>
                <span className="bt-value">{result.stats.trade_count}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">胜率</span>
                <span className="bt-value">{fmt(result.stats.win_rate)}%</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">盈亏比</span>
                <span className="bt-value">{fmt(result.stats.profit_factor)}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">最大回撤</span>
                {/* 单 0306 三.2：前缀符号 + 有符号数 必须包 Math.abs，防「-−1.2%」双负号 */}
                <span className="bt-value down">-{fmt(Math.abs(result.stats.max_drawdown))}%</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">夏普比率</span>
                <span className="bt-value">{fmt(result.stats.sharpe)}</span>
              </div>
              <div className="bt-stat">
                <span className="bt-label">平均盈利/亏损</span>
                <span className="bt-value">{fmt(result.stats.avg_win)}% / {fmt(result.stats.avg_loss)}%</span>
              </div>
            </div>
          </div>

          <div className="panel">
            <h3 className="panel-title">交易明细（{result.trades.length} 笔）</h3>
            <div className="screener-table">
              <div className="srow thead">
                <span>买入日</span>
                <span>买入价</span>
                <span>卖出日</span>
                <span>卖出价</span>
                <span>收益</span>
                <span>持有</span>
                <span>出场原因</span>
              </div>
              {result.trades.map((t, i) => (
                <div className="srow" key={i}>
                  <span className="muted">{t.buy_date}</span>
                  <span>{fmt(t.buy_price, 3)}</span>
                  <span className="muted">{t.sell_date}</span>
                  <span>{fmt(t.sell_price, 3)}</span>
                  <span className={t.pnl_pct >= 0 ? 'up' : 'down'}>
                    {t.pnl_pct >= 0 ? '+' : ''}
                    {fmt(t.pnl_pct)}%
                  </span>
                  <span>{t.hold_days}天</span>
                  <span className="muted">{t.reason}</span>
                </div>
              ))}
            </div>
            <div className="hint muted mt-3">
              出场规则：跌破MA20 / 止损{stopLoss}% / 持有{holdDays}天 任一满足即卖出
            </div>
          </div>
        </>
      )}
    </div>
  )
}

import { useCallback, useEffect, useState } from 'react'
import { api, type RealPosition, type RealTradeItem } from '../api/client'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

const today = () => new Date().toISOString().slice(0, 10)

/** 实时覆盖值（2s 滚动：现价/涨跌） */
export interface RtQuote {
  close: number | null
  pct_chg: number | null
}

export default function RealPositionPanel({
  positions,
  rt,
  onPick,
  onRefresh,
}: {
  positions: RealPosition[]
  rt: Record<string, RtQuote>
  onPick: (code: string) => void
  onRefresh: () => void
}) {
  const [trades, setTrades] = useState<RealTradeItem[]>([])
  const [showTrades, setShowTrades] = useState(false)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  // 买入表单
  const [buyOpen, setBuyOpen] = useState(false)
  const [buyForm, setBuyForm] = useState({ code: '', price: '', qty: '', date: today(), stop: '', note: '' })
  // 卖出表单（选中持仓）
  const [sellFor, setSellFor] = useState<RealPosition | null>(null)
  const [sellForm, setSellForm] = useState({ price: '', qty: '', date: today(), reason: '' })
  // 止损表单
  const [stopFor, setStopFor] = useState<RealPosition | null>(null)
  const [stopVal, setStopVal] = useState('')

  const loadTrades = useCallback(() => {
    api.realTrades(20).then(setTrades).catch(() => undefined)
  }, [])

  useEffect(() => {
    if (showTrades) loadTrades()
  }, [showTrades, loadTrades])

  const doBuy = async () => {
    setError('')
    if (!buyForm.code.trim() || !buyForm.price || !buyForm.qty) {
      setError('买入需填写：代码 / 价格 / 数量')
      return
    }
    try {
      await api.realBuy({
        ts_code: buyForm.code.trim(),
        price: parseFloat(buyForm.price),
        qty: parseInt(buyForm.qty, 10),
        trade_date: buyForm.date || today(),
        stop_price: buyForm.stop ? parseFloat(buyForm.stop) : null,
        note: buyForm.note.trim(),
      })
      setMsg('已记录买入 ✓')
      setBuyOpen(false)
      setBuyForm({ code: '', price: '', qty: '', date: today(), stop: '', note: '' })
      loadTrades()
      onRefresh()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : '买入失败')
    }
  }

  const doSell = async () => {
    if (!sellFor) return
    setError('')
    if (!sellForm.price || !sellForm.qty) {
      setError('卖出需填写：价格 / 数量')
      return
    }
    try {
      const r = await api.realSell({
        ts_code: sellFor.ts_code,
        price: parseFloat(sellForm.price),
        qty: parseInt(sellForm.qty, 10),
        trade_date: sellForm.date || today(),
        reason: sellForm.reason.trim(),
      })
      setMsg(`已记录卖出 ✓ 盈亏 ${r.pnl >= 0 ? '+' : ''}${fmt(r.pnl)} 元${r.closed ? '（已清仓）' : ''}`)
      setSellFor(null)
      setSellForm({ price: '', qty: '', date: today(), reason: '' })
      loadTrades()
      onRefresh()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : '卖出失败')
    }
  }

  const doSetStop = async () => {
    if (!stopFor) return
    setError('')
    try {
      await api.realSetStop(stopFor.id, stopVal ? parseFloat(stopVal) : null)
      setMsg(stopVal ? `已设止损 ${stopVal} ✓` : '已取消止损')
      setStopFor(null)
      setStopVal('')
      onRefresh()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : '设置失败')
    }
  }

  const doDelete = async (p: RealPosition) => {
    if (!window.confirm(`删除持仓记录 ${p.name}（流水保留）？`)) return
    await api.realDelete(p.id)
    setMsg('已删除持仓记录')
    onRefresh()
  }

  const totalMv = positions.reduce((acc, p) => {
    const close = rt[p.symbol]?.close ?? p.close
    return acc + (close ?? 0) * p.qty
  }, 0)
  const totalCost = positions.reduce((acc, p) => acc + p.cost_total, 0)
  const totalPnl = totalMv - totalCost
  const totalPct = totalCost > 0 ? (totalPnl / totalCost) * 100 : 0

  return (
    <div className="panel real-position-panel" style={{ marginBottom: 14 }}>
      <div className="panel-title-row">
        <h3 className="panel-title">💼 真实持仓（{positions.length}）</h3>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          {positions.length > 0 && (
            <span className={`bt-value ${cls(totalPnl)}`} style={{ fontSize: 13 }}>
              市值 {fmt(totalMv, 0)} · 浮盈 <span className={cls(totalPnl)}>{totalPnl >= 0 ? '+' : ''}{fmt(totalPnl, 0)}（{totalPct >= 0 ? '+' : ''}{fmt(totalPct)}%）</span>
            </span>
          )}
          <button className="mini-btn" onClick={() => setShowTrades((s) => !s)}>{showTrades ? '收起流水' : '买卖流水'}</button>
          <button className="mini-btn" onClick={() => setBuyOpen((s) => !s)}>{buyOpen ? '取消' : '+ 记买入'}</button>
        </div>
      </div>

      {error && <div className="error-banner">⚠ {error}</div>}
      {msg && <div className="hint" style={{ color: 'var(--accent)' }}>✓ {msg}</div>}

      {/* 买入表单 */}
      {buyOpen && (
        <div className="panel" style={{ marginBottom: 12, padding: 12 }}>
          <div className="form-grid">
            <label>代码<input value={buyForm.code} onChange={(e) => setBuyForm({ ...buyForm, code: e.target.value })} placeholder="如 600519" /></label>
            <label>成交价<input value={buyForm.price} onChange={(e) => setBuyForm({ ...buyForm, price: e.target.value })} type="number" placeholder="如 1500" /></label>
            <label>数量(股)<input value={buyForm.qty} onChange={(e) => setBuyForm({ ...buyForm, qty: e.target.value })} type="number" placeholder="如 100" /></label>
            <label>日期<input value={buyForm.date} onChange={(e) => setBuyForm({ ...buyForm, date: e.target.value })} type="date" /></label>
            <label>止损价(可选)<input value={buyForm.stop} onChange={(e) => setBuyForm({ ...buyForm, stop: e.target.value })} type="number" placeholder="如 1380" /></label>
            <label>备注(买入逻辑)<input value={buyForm.note} onChange={(e) => setBuyForm({ ...buyForm, note: e.target.value })} placeholder="可选" /></label>
          </div>
          <button className="run-btn" style={{ padding: '8px 20px', fontSize: 13 }} onClick={doBuy}>记录买入</button>
        </div>
      )}

      {/* 卖出表单 */}
      {sellFor && (
        <div className="panel" style={{ marginBottom: 12, padding: 12 }}>
          <h4 className="forecast-section-title">卖出 {sellFor.name}（持仓 {sellFor.qty} 股 @ {fmt(sellFor.avg_cost)}）</h4>
          <div className="form-grid">
            <label>成交价<input value={sellForm.price} onChange={(e) => setSellForm({ ...sellForm, price: e.target.value })} type="number" placeholder="如 1550" /></label>
            <label>数量(股)<input value={sellForm.qty} onChange={(e) => setSellForm({ ...sellForm, qty: e.target.value })} type="number" placeholder={`最多 ${sellFor.qty}`} /></label>
            <label>日期<input value={sellForm.date} onChange={(e) => setSellForm({ ...sellForm, date: e.target.value })} type="date" /></label>
            <label>原因<input value={sellForm.reason} onChange={(e) => setSellForm({ ...sellForm, reason: e.target.value })} placeholder="如 止损/止盈" /></label>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="run-btn" style={{ padding: '8px 20px', fontSize: 13 }} onClick={doSell}>记录卖出</button>
            <button className="back-btn" onClick={() => setSellFor(null)}>取消</button>
          </div>
        </div>
      )}

      {/* 止损表单 */}
      {stopFor && (
        <div className="panel" style={{ marginBottom: 12, padding: 12 }}>
          <h4 className="forecast-section-title">设置止损 {stopFor.name}</h4>
          <div className="form-grid">
            <label>止损价（留空取消）<input value={stopVal} onChange={(e) => setStopVal(e.target.value)} type="number" placeholder="如 1380" /></label>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="run-btn" style={{ padding: '8px 20px', fontSize: 13 }} onClick={doSetStop}>保存</button>
            <button className="back-btn" onClick={() => setStopFor(null)}>取消</button>
          </div>
        </div>
      )}

      {/* 持仓列表 */}
      {positions.length === 0 ? (
        <p className="muted" style={{ padding: 10 }}>
          暂无真实持仓 —— 点「+ 记买入」录入你的持仓（也可用于同步蜻蜓点金等券商持仓）。盘中 2s 实时盈亏。
        </p>
      ) : (
        <div className="screener-table">
          <div className="srow thead">
            <span>名称</span>
            <span>现价 / 成本</span>
            <span>数量</span>
            <span>浮盈(元)</span>
            <span>浮盈%</span>
            <span>止损</span>
            <span>操作</span>
          </div>
          {positions.map((p) => {
            const live = rt[p.symbol]
            const close = live?.close ?? p.close
            const pnl = close != null ? (close - p.avg_cost) * p.qty : null
            const pct = close != null && p.avg_cost ? ((close - p.avg_cost) / p.avg_cost) * 100 : null
            return (
              <div className="srow" key={p.id}>
                <span className="sname" style={{ cursor: 'pointer' }} onClick={() => onPick(p.symbol)}>
                  {p.name} <span className="muted" style={{ fontSize: 10 }}>{p.symbol}</span>
                </span>
                <span className={cls(live?.pct_chg)}>
                  {fmt(close)} / {fmt(p.avg_cost)}
                </span>
                <span>{p.qty}</span>
                <span className={cls(pnl)}>{pnl != null && pnl > 0 ? '+' : ''}{fmt(pnl, 0)}</span>
                <span className={cls(pct)}>{pct != null && pct > 0 ? '+' : ''}{fmt(pct)}%</span>
                <span className={p.stop_price != null && close != null && p.stop_price >= close ? 'down' : 'muted'}>
                  {p.stop_price != null ? fmt(p.stop_price) : '—'}
                </span>
                <span style={{ display: 'flex', gap: 6 }}>
                  <button className="mini-btn" onClick={() => setSellFor(p)}>卖出</button>
                  <button className="mini-btn" onClick={() => { setStopFor(p); setStopVal(p.stop_price != null ? String(p.stop_price) : '') }}>止损</button>
                  <button className="mini-btn danger" onClick={() => doDelete(p)}>删</button>
                </span>
              </div>
            )
          })}
        </div>
      )}

      {/* 流水 */}
      {showTrades && (
        <div className="screener-table" style={{ marginTop: 10 }}>
          <div className="srow thead">
            <span>日期</span>
            <span>名称</span>
            <span>方向</span>
            <span>价格</span>
            <span>数量</span>
            <span>盈亏</span>
            <span>原因</span>
          </div>
          {trades.length === 0 && <p className="muted" style={{ padding: 8 }}>暂无流水</p>}
          {trades.map((t) => (
            <div className="srow" key={t.id}>
              <span className="muted">{t.trade_date}</span>
              <span className="sname">{t.name}</span>
              <span className={t.action === 'buy' ? 'up' : 'down'}>{t.action === 'buy' ? '买入' : '卖出'}</span>
              <span>{fmt(t.price)}</span>
              <span>{t.qty}</span>
              <span className={cls(t.pnl)}>
                {t.action === 'sell' && t.pnl != null ? `${t.pnl > 0 ? '+' : ''}${fmt(t.pnl)}（${t.pnl_pct != null && t.pnl_pct > 0 ? '+' : ''}${fmt(t.pnl_pct)}%）` : '—'}
              </span>
              <span className="muted">{t.reason || '—'}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

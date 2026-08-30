import { useCallback, useEffect, useState } from 'react'
import { api, type JournalData, type LossAttribution } from '../api/client'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

function cls(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

function todayStr(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

const ACTION_NAMES: Record<string, string> = { buy: '买入', sell: '卖出', observe: '观察' }
const MOOD_NAMES = ['', '恐慌', '谨慎', '平静', '积极', '贪婪']

function JournalRow({ item, onChanged }: { item: JournalData['items'][0]; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({
    review: item.review, lesson: item.lesson, mood: String(item.mood ?? 3), action: item.action, price: item.price != null ? String(item.price) : '', pnl_pct: item.pnl_pct != null ? String(item.pnl_pct) : '',
  })

  const save = async () => {
    await api.journalUpdate(item.id, {
      review: form.review, lesson: form.lesson,
      mood: parseInt(form.mood) || 3, action: form.action,
      price: form.price ? parseFloat(form.price) : null,
      pnl_pct: form.pnl_pct ? parseFloat(form.pnl_pct) : null,
    })
    setOpen(false)
    onChanged()
  }

  return (
    <div className="plan-card">
      <div className="plan-head">
        <span className="plan-stock">{item.name || item.symbol}</span>
        <span className={`plan-badge ${item.action === 'buy' ? 'executed' : item.action === 'sell' ? 'closed' : 'abandoned'}`}>{ACTION_NAMES[item.action] || item.action}</span>
        <span className="muted" style={{ fontSize: 12 }}>{item.trade_date}</span>
        {item.pnl_pct != null && (
          <span className={cls(item.pnl_pct)} style={{ fontWeight: 700 }}>{item.pnl_pct > 0 ? '+' : ''}{fmt(item.pnl_pct)}%</span>
        )}
        <span className="muted" style={{ fontSize: 11 }}>情绪 {MOOD_NAMES[item.mood ?? 3]}</span>
      </div>
      <div className="plan-meta">
        {item.price != null && <span>价格 <em>{fmt(item.price)}</em></span>}
        {item.qty != null && <span>股数 <em>{fmt(item.qty, 0)}</em></span>}
        {item.logic && <span className="plan-logic" style={{ margin: 0 }}>逻辑：{item.logic}</span>}
      </div>
      <div className="plan-actions">
        <button className="mini-btn" onClick={() => setOpen((v) => !v)}>{open ? '收起' : '复盘/编辑'}</button>
        <button
          className="mini-btn danger"
          onClick={async () => { if (window.confirm('删除这条日记？')) { await api.journalDelete(item.id); onChanged() } }}
        >删除</button>
      </div>
      {open && (
        <div className="plan-inline-form" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
          <textarea value={form.review} onChange={(e) => setForm({ ...form, review: e.target.value })} placeholder="复盘结论（结果 vs 预期）" rows={2} />
          <textarea value={form.lesson} onChange={(e) => setForm({ ...form, lesson: e.target.value })} placeholder="教训（纪律问题）" rows={2} />
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <select value={form.action} onChange={(e) => setForm({ ...form, action: e.target.value })}>
              <option value="buy">买入</option>
              <option value="sell">卖出</option>
              <option value="observe">观察</option>
            </select>
            <input value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} placeholder="价格" type="number" style={{ width: 90 }} />
            <input value={form.pnl_pct} onChange={(e) => setForm({ ...form, pnl_pct: e.target.value })} placeholder="盈亏%" type="number" style={{ width: 90 }} />
            <select value={form.mood} onChange={(e) => setForm({ ...form, mood: e.target.value })}>
              {[1, 2, 3, 4, 5].map((m) => <option key={m} value={m}>{MOOD_NAMES[m]}</option>)}
            </select>
            <button className="run-btn" style={{ padding: '6px 16px', fontSize: 12 }} onClick={save}>保存</button>
          </div>
        </div>
      )}
    </div>
  )
}

export default function JournalPage({ onBack }: { onBack: () => void }) {
  const [data, setData] = useState<JournalData | null>(null)
  const [attr, setAttr] = useState<LossAttribution | null>(null)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('')
  const [showCount, setShowCount] = useState(30)
  const [form, setForm] = useState({
    trade_date: todayStr(), symbol: '', action: 'buy', price: '', qty: '',
    pnl_pct: '', logic: '', review: '', lesson: '', mood: '3',
  })

  const load = useCallback(async (action: string) => {
    try {
      const [d, a] = await Promise.all([api.journalList(100, action, 90), api.journalLossAttr(180).catch(() => null)])
      setData(d)
      setAttr(a)
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load(filter)
  }, [load, filter])

  const create = async () => {
    setError('')
    if (!form.symbol.trim() || !form.trade_date) return
    try {
      await api.journalCreate({
        trade_date: form.trade_date, symbol: form.symbol.trim(), action: form.action,
        price: form.price ? parseFloat(form.price) : null,
        qty: form.qty ? parseFloat(form.qty) : null,
        pnl_pct: form.pnl_pct ? parseFloat(form.pnl_pct) : null,
        logic: form.logic, review: form.review, lesson: form.lesson,
        mood: parseInt(form.mood) || 3,
      })
      setForm({ ...form, symbol: '', price: '', qty: '', pnl_pct: '', logic: '', review: '', lesson: '' })
      load(filter)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const s = data?.stats
  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">交易日记</span>
          <span className="stock-code">P3 · 记录→复盘→纪律自查：胜率与连续亏损盯紧，亏钱轻仓空仓、犯错快止损</span>
        </div>
      </header>

      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 统计 */}
      {s && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <h3 className="panel-title">近 90 天统计</h3>
          <div className="bt-stats">
            <div className="bt-stat"><span className="bt-label">记录笔数</span><span className="bt-value">{s.total}</span></div>
            <div className="bt-stat"><span className="bt-label">胜率（有盈亏记录）</span><span className="bt-value">{fmt(s.win_rate, 1)}%</span></div>
            <div className="bt-stat"><span className="bt-label">平均盈亏</span><span className={`bt-value ${cls(s.avg_pnl)}`}>{s.avg_pnl > 0 ? '+' : ''}{fmt(s.avg_pnl)}%</span></div>
            <div className="bt-stat"><span className="bt-label">盈亏合计</span><span className={`bt-value ${cls(s.total_pnl)}`}>{s.total_pnl > 0 ? '+' : ''}{fmt(s.total_pnl)}%</span></div>
            <div className="bt-stat"><span className="bt-label">最长连亏</span><span className="bt-value">{s.max_loss_streak} 笔</span></div>
            <div className="bt-stat"><span className="bt-label">当前连亏</span><span className={`bt-value ${s.current_streak > 0 ? 'up' : ''}`}>{s.current_streak > 0 ? `${s.current_streak} 笔` : '无'}</span></div>
          </div>
          {s.max_loss_streak >= 3 && (
            <p className="strategy-monitor fail" style={{ marginTop: 10, marginBottom: 0 }}>⚠ 出现 {s.max_loss_streak} 笔连亏——按纪律应降档：暂停交易或减半仓位，复盘找原因。</p>
          )}
        </div>
      )}

      {/* 亏损归因 */}
      {attr && attr.loss_count > 0 && (
        <div className="panel" style={{ marginBottom: 16 }}>
          <h3 className="panel-title">亏损归因（近 180 天 · {attr.loss_count} 笔亏损 / {fmt(attr.loss_pct, 0)}%）</h3>
          <div className="risk-grid">
            <div>
              <p className="ms-sub-title" style={{ marginTop: 0 }}>按操作类型</p>
              <div className="screener-table">
                {Object.entries(attr.by_action).map(([a, v]) => (
                  <div className="srow" key={a} style={{ gridTemplateColumns: '80px 80px 1fr' }}>
                    <span>{ACTION_NAMES[a] || a}</span>
                    <span className="up">{v.count} 笔</span>
                    <span className="muted">{fmt(v.avg)}%</span>
                  </div>
                ))}
              </div>
              <p className="ms-sub-title">亏损幅度分布</p>
              <div className="ladder-chips">
                <span className="ladder-chip base" style={{ cursor: 'default' }}>小亏 {attr.loss_size.small}</span>
                <span className="ladder-chip mid" style={{ cursor: 'default' }}>中亏 {attr.loss_size.mid}</span>
                <span className="ladder-chip high" style={{ cursor: 'default' }}>大亏 {attr.loss_size.big}</span>
              </div>
            </div>
            <div>
              <p className="ms-sub-title" style={{ marginTop: 0 }}>亏损时情绪分布</p>
              <div className="screener-table">
                {Object.entries(attr.by_mood).map(([m, v]) => (
                  <div className="srow" key={m} style={{ gridTemplateColumns: '80px 80px 1fr' }}>
                    <span>{MOOD_NAMES[Number(m)] || m}</span>
                    <span className="up">{v.count} 笔</span>
                    <span className="muted">{fmt(v.avg)}%</span>
                  </div>
                ))}
              </div>
              {attr.top_lessons.length > 0 && (
                <>
                  <p className="ms-sub-title">高频教训</p>
                  <div className="plan-verdict warn" style={{ marginTop: 0 }}>
                    {attr.top_lessons.slice(0, 3).map((t, i) => <div key={i}>· {t}</div>)}
                  </div>
                </>
              )}
            </div>
          </div>
          {attr.by_mood['4'] && attr.by_mood['5'] && (attr.by_mood['4'].count + attr.by_mood['5'].count) >= attr.loss_count * 0.5 && (
            <p className="strategy-monitor fail" style={{ marginBottom: 0, marginTop: 10 }}>⚠ 半数以上亏损发生在积极/贪婪情绪下——提示：追高和满仓冲动是最大亏损源。</p>
          )}
        </div>
      )}

      {/* 新建 */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <h3 className="panel-title">记一笔</h3>
        <div className="form-grid">
          <label>日期<input value={form.trade_date} onChange={(e) => setForm({ ...form, trade_date: e.target.value })} /></label>
          <label>代码<input value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} placeholder="600519" /></label>
          <label>操作
            <select value={form.action} onChange={(e) => setForm({ ...form, action: e.target.value })}>
              <option value="buy">买入</option><option value="sell">卖出</option><option value="observe">观察</option>
            </select>
          </label>
          <label>价格<input value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} type="number" /></label>
          <label>股数<input value={form.qty} onChange={(e) => setForm({ ...form, qty: e.target.value })} type="number" /></label>
          <label>盈亏 %<input value={form.pnl_pct} onChange={(e) => setForm({ ...form, pnl_pct: e.target.value })} type="number" /></label>
          <label>情绪
            <select value={form.mood} onChange={(e) => setForm({ ...form, mood: e.target.value })}>
              {[1, 2, 3, 4, 5].map((m) => <option key={m} value={m}>{MOOD_NAMES[m]}</option>)}
            </select>
          </label>
          <label>买入逻辑/理由<input value={form.logic} onChange={(e) => setForm({ ...form, logic: e.target.value })} /></label>
        </div>
        <label style={{ display: 'block', marginBottom: 10 }}>复盘结论
          <textarea value={form.review} onChange={(e) => setForm({ ...form, review: e.target.value })} rows={2} style={{ width: '100%', marginTop: 4 }} />
        </label>
        <label style={{ display: 'block', marginBottom: 10 }}>教训
          <textarea value={form.lesson} onChange={(e) => setForm({ ...form, lesson: e.target.value })} rows={2} style={{ width: '100%', marginTop: 4 }} />
        </label>
        <button className="run-btn" style={{ padding: '8px 22px', fontSize: 13 }} onClick={create}>保存日记</button>
      </div>

      {/* 列表 */}
      <div className="cat-tabs" style={{ marginBottom: 14 }}>
        {[['', '全部'], ['buy', '买入'], ['sell', '卖出'], ['observe', '观察']].map(([k, label]) => (
          <button key={k} className={`cat-tab ${filter === k ? 'active' : ''}`} onClick={() => setFilter(k)}>{label}</button>
        ))}
      </div>
      {!data ? (
        <div className="loading"><div className="loader" /></div>
      ) : data.items.length === 0 ? (
        <p className="muted">暂无日记。坚持记录才能复盘，复盘才能少亏。</p>
      ) : (
        <>
          {data.items.slice(0, showCount).map((it) => <JournalRow key={it.id} item={it} onChanged={() => load(filter)} />)}
          {data.items.length > showCount && (
            <button
              className="run-btn"
              style={{ width: '100%', padding: '9px 0', fontSize: 13, background: 'transparent', color: 'var(--accent)', border: '1px solid var(--card-border-glow)' }}
              onClick={() => setShowCount((c) => c + 30)}
            >
              加载更多（已显示 {Math.min(showCount, data.items.length)} / {data.items.length}）
            </button>
          )}
        </>
      )}
    </div>
  )
}

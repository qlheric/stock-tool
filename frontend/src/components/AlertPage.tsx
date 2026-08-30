import { useCallback, useEffect, useState } from 'react'
import { api, type AlertRecord, type AlertRule } from '../api/client'

const COND_LABELS: Record<string, string> = {
  price: '价格',
  indicator: '指标',
  fund: '资金',
}

const COND_TYPES = [
  { value: 'price', label: '价格突破/跌破' },
  { value: 'indicator', label: '指标信号' },
  { value: 'fund', label: '大单资金' },
]

const INDICATOR_OPTS = [
  { value: 'macd_golden', label: 'MACD金叉' },
  { value: 'kdj_golden', label: 'KDJ金叉' },
  { value: 'rsi_oversold', label: 'RSI超卖(<30)' },
  { value: 'rsi_overbought', label: 'RSI超买(>70)' },
  { value: 'volume_surge', label: '放量(量比≥2)' },
]

function fmtTime(s: string): string {
  return s ? s.slice(5, 16) : '--'
}

export default function AlertPage({ onBack }: { onBack: () => void }) {
  const [rules, setRules] = useState<AlertRule[]>([])
  const [records, setRecords] = useState<AlertRecord[]>([])
  const [showForm, setShowForm] = useState(false)
  const [error, setError] = useState('')

  // 表单状态
  const [fTsCode, setFTsCode] = useState('000001')
  const [fName, setFName] = useState('')
  const [fType, setFType] = useState('price')
  const [fOp, setFOp] = useState('gt')
  const [fValue, setFValue] = useState('')
  const [fInd, setFInd] = useState('macd_golden')
  const [fCooldown, setFCooldown] = useState(30)

  const load = useCallback(async () => {
    try {
      const [r, rec] = await Promise.all([api.alertRules(), api.alertRecords(30)])
      setRules(r)
      setRecords(rec)
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
    const t = setInterval(load, 15000)
    return () => clearInterval(t)
  }, [load])

  const createRule = async () => {
    setError('')
    if (!fTsCode.trim()) {
      setError('请输入股票代码')
      return
    }
    let params: Record<string, unknown> = {}
    if (fType === 'price') {
      if (!fValue) {
        setError('请输入触发价格')
        return
      }
      params = { op: fOp, value: parseFloat(fValue) }
    } else if (fType === 'indicator') {
      params = { ind: fInd }
    } else {
      params = { type: 'big_deal_buy' }
    }
    try {
      await api.createAlertRule({
        ts_code: fTsCode,
        name: fName || `${fTsCode}预警`,
        cond_type: fType,
        params,
        channels: ['inapp'],
        cooldown_minutes: fCooldown,
      })
      setShowForm(false)
      setFTsCode('000001')
      setFName('')
      setFValue('')
      load()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const toggleRule = async (r: AlertRule) => {
    await api.updateAlertRule(r.id, { enabled: r.enabled ? 0 : 1 })
    load()
  }

  const removeRule = async (id: number) => {
    await api.deleteAlertRule(id)
    load()
  }

  const scanNow = async () => {
    try {
      const r = await api.scanAlerts()
      setError(`扫描完成：检查 ${r.checked} 条规则，触发 ${r.triggered} 条`)
      load()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">预警中心</span>
          <span className="stock-code">价格 / 指标 / 资金条件 · 盘中自动扫描</span>
        </div>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button className="run-btn" style={{ padding: '8px 18px', fontSize: 12 }} onClick={scanNow}>立即扫描</button>
          <button className="run-btn" style={{ padding: '8px 18px', fontSize: 12 }} onClick={() => setShowForm(true)}>
            + 新建规则
          </button>
        </div>
      </header>

      {error && <div className="error-banner">⚠ {error}</div>}

      {/* 新建表单 */}
      {showForm && (
        <div className="panel alert-form">
          <h3 className="panel-title">新建预警规则</h3>
          <div className="form-grid">
            <label>
              股票代码
              <input value={fTsCode} onChange={(e) => setFTsCode(e.target.value)} placeholder="如 000001" />
            </label>
            <label>
              规则名称
              <input value={fName} onChange={(e) => setFName(e.target.value)} placeholder="可选" />
            </label>
            <label>
              条件类型
              <select value={fType} onChange={(e) => setFType(e.target.value)}>
                {COND_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </select>
            </label>

            {fType === 'price' && (
              <>
                <label>
                  方向
                  <select value={fOp} onChange={(e) => setFOp(e.target.value)}>
                    <option value="gt">突破（价格 &gt;）</option>
                    <option value="lt">跌破（价格 &lt;）</option>
                  </select>
                </label>
                <label>
                  触发价格
                  <input value={fValue} onChange={(e) => setFValue(e.target.value)} placeholder="如 12.5" type="number" step="0.01" />
                </label>
              </>
            )}

            {fType === 'indicator' && (
              <label>
                指标条件
                <select value={fInd} onChange={(e) => setFInd(e.target.value)}>
                  {INDICATOR_OPTS.map((o) => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
              </label>
            )}

            <label>
              冷却时间(分钟)
              <input
                value={fCooldown}
                onChange={(e) => setFCooldown(parseInt(e.target.value) || 30)}
                type="number"
                min={1}
              />
            </label>
          </div>
          <div className="form-actions">
            <button className="run-btn" onClick={createRule}>保存规则</button>
            <button className="back-btn" onClick={() => setShowForm(false)}>取消</button>
          </div>
        </div>
      )}

      {/* 规则列表 */}
      <div className="panel" style={{ marginBottom: 16 }}>
        <h3 className="panel-title">预警规则（{rules.length}）</h3>
        {rules.length === 0 && <p className="muted">暂无规则，点击右上角"新建规则"创建</p>}
        <div className="alert-rules">
          {rules.map((r) => (
            <div className="alert-rule-item" key={r.id}>
              <div className="rule-main">
                <span className="rule-name">{r.name}</span>
                <span className="rule-code muted">{r.symbol}</span>
                <span className="rule-type">{COND_LABELS[r.cond_type] || r.cond_type}</span>
                <span className="rule-params muted">
                  {r.cond_type === 'price' && `${r.params.op === 'gt' ? '突破' : '跌破'} ${String(r.params.value)}`}
                  {r.cond_type === 'indicator' && String(r.params.ind)}
                  {r.cond_type === 'fund' && '大单买入'}
                </span>
              </div>
              <div className="rule-actions">
                <span className={`status-pill ${r.enabled ? '' : 'off'}`}>{r.enabled ? '启用' : '停用'}</span>
                <button className="mini-btn" onClick={() => toggleRule(r)}>{r.enabled ? '停用' : '启用'}</button>
                <button className="mini-btn danger" onClick={() => removeRule(r.id)}>删除</button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* 触发记录 */}
      <div className="panel">
        <h3 className="panel-title">最近触发记录（{records.length}）</h3>
        {records.length === 0 && <p className="muted">暂无触发记录</p>}
        <div className="alert-records">
          {records.map((r) => (
            <div className="alert-record-item" key={r.id}>
              <span className="record-time muted">{fmtTime(r.triggered_at)}</span>
              <span className="record-content">{r.content}</span>
              <span className="status-pill">{r.status}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

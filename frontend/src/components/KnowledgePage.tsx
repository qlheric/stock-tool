import { useCallback, useEffect, useState } from 'react'
import { api, type KnowledgeData } from '../api/client'
import { EmptyState } from './EmptyState'

type Tab = 'all' | string

export default function KnowledgePage({ onBack }: { onBack: () => void }) {
  const [data, setData] = useState<KnowledgeData | null>(null)
  const [cat, setCat] = useState<Tab>('all')
  const [error, setError] = useState('')

  const load = useCallback(async (c: string) => {
    try {
      setData(await api.knowledge(c === 'all' ? '' : c))
      setError('')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load(cat)
  }, [load, cat])

  const catColor = (c: string) =>
    c === '龙头战法' ? 'up'
      : c === '打板' ? 'emotion-hot'
        : c === '低吸' ? 'emotion-warm'
          : c === '趋势' ? 'dragon-inflect'
            : c === '纪律' ? 'flat'
              : ''

  return (
    <div className="page">
      <header className="stock-topbar">
        <button className="back-btn" onClick={onBack}>← 大盘</button>
        <div className="stock-title">
          <span className="stock-name">战法知识库</span>
          <span className="stock-code">P3 · 认知复利：打板 / 低吸 / 趋势 / 龙头，含触发条件·止损·适用环境</span>
        </div>
      </header>

      {error && <div className="error-banner">⚠ {error}</div>}

      {data && (
        <div className="cat-tabs mb-4">
          <button key="all" className={`cat-tab ${cat === 'all' ? 'active' : ''}`} onClick={() => setCat('all')}>全部</button>
          {data.categories.map((c) => (
            <button key={c} className={`cat-tab ${cat === c ? 'active' : ''}`} onClick={() => setCat(c)}>{c}</button>
          ))}
        </div>
      )}

      {!data ? (
        <div className="loading"><div className="loader" /></div>
      ) : data.items.length === 0 ? (
        <div className="panel"><EmptyState icon="📚" title="暂无战法数据" desc="种子数据初始化后展示。" /></div>
      ) : (
        data.items.map((k) => (
          <div className="panel mb-3" key={k.key}>
            <div className="plan-head">
              <span className="stock-name text-xl">{k.name}</span>
              <span className={`plan-badge ${catColor(k.category)}`}>{k.category}</span>
              {k.source && <span className="muted text-sm">{k.source}</span>}
            </div>
            <div className="knowledge-grid">
              {k.env && <div className="plan-verdict ok mt-0"><strong>适用环境：</strong>{k.env}</div>}
              {k.trigger && <div className="plan-verdict warn mt-0"><strong>触发条件：</strong>{k.trigger}</div>}
              {k.entry && <div className="plan-verdict mt-0" style={{ background: 'rgba(20, 28, 40, .5)', border: '1px solid var(--card-border)' }}><strong>买入要点：</strong>{k.entry}</div>}
              {k.stop && <div className="plan-verdict fail mt-0"><strong>止损规则：</strong>{k.stop}</div>}
              {k.exit && <div className="plan-verdict mt-0" style={{ background: 'rgba(20, 28, 40, .5)', border: '1px solid var(--card-border)' }}><strong>卖出规则：</strong>{k.exit}</div>}
              {k.risk && <div className="plan-verdict warn mt-0"><strong>风险提示：</strong>{k.risk}</div>}
            </div>
          </div>
        ))
      )}
      <footer className="footer">战法内容提炼自《23位游资心法》，仅供学习研究，不构成投资建议</footer>
    </div>
  )
}

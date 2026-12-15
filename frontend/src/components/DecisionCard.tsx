import { useEffect, useState } from 'react'
import { api } from '../api/client'

/** 预告类型 → 颜色（利好红 / 利空绿 / 中性黄，A股红涨绿跌）。 */
const TYPE_COLOR: Record<string, string> = {
  预增: 'var(--up)', 扭亏: 'var(--up)', 略增: 'var(--up)', 续盈: 'var(--up)',
  续亏: 'var(--down)', 略减: 'var(--down)', 预减: 'var(--down)', 首亏: 'var(--down)', 增亏: 'var(--down)',
  减亏: 'var(--warn)', 不确定: 'var(--warn)',
}

/** 今日决策卡（简洁）：模型判断一句话 + 预告方向 chips + 新闻发酵 3 条。 */
export default function DecisionCard() {
  const [today, setToday] = useState<Awaited<ReturnType<typeof api.dashboardToday>> | null>(null)
  const [fc, setFc] = useState<Awaited<ReturnType<typeof api.forecastDirection>> | null>(null)
  const [mj, setMj] = useState<Awaited<ReturnType<typeof api.modelJudgment>>>([])
  const [wp, setWp] = useState<Awaited<ReturnType<typeof api.winningPick>>>([])
  const [so, setSo] = useState<Awaited<ReturnType<typeof api.shadowObservation>> | null>(null)

  useEffect(() => {
    api.dashboardToday(7).then(setToday).catch(() => undefined)
    api.forecastDirection(7).then(setFc).catch(() => undefined)
    api.modelJudgment().then(setMj).catch(() => undefined)
    api.winningPick().then(setWp).catch(() => undefined)
    api.shadowObservation().then(setSo).catch(() => undefined)
  }, [])

  const claude = mj.find((m) => m.model === 'claude')
  const gpt = mj.find((m) => m.model === 'gpt')
  const hasAny = claude || gpt || (fc && Object.keys(fc.distribution).length > 0) || (today && today.news.length > 0) || wp.length > 0

  // 2026-12-16 前端清理：本卡已提到首屏顶部，空态返回 null 会让人以为模块丢失 → 给占位面板
  if (!hasAny) {
    return (
      <div className="panel" style={{ padding: 12 }}>
        <div className="panel-title-row">
          <h3 className="panel-title">🧠 今日决策</h3>
          <span className="muted" style={{ fontSize: 11 }}>模型判断=参考信号，非交易指令</span>
        </div>
        <p className="muted" style={{ fontSize: 13, margin: 0 }}>
          今日决策待生成（盘后 21:15 必胜候选 · 21:30 模型判断/预告/新闻 尚未就绪）
        </p>
      </div>
    )
  }

  return (
    <div className="panel" style={{ padding: 12 }}>
      <div className="panel-title-row">
        <h3 className="panel-title">🧠 今日决策</h3>
        <span className="muted" style={{ fontSize: 11 }}>模型判断=参考信号，非交易指令</span>
      </div>

      {/* 模型判断一句话（只留 target，逻辑/风险折叠） */}
      {(claude || gpt) && (
        <div style={{ marginBottom: 8 }}>
          {claude && (
            <div style={{ fontSize: 13, marginBottom: 4 }}>
              <b style={{ color: 'var(--warn)' }}>Claude</b>：{claude.target}
            </div>
          )}
          {gpt && (
            <div style={{ fontSize: 13 }}>
              <b style={{ color: 'var(--warn)' }}>GPT</b>：{gpt.target}
            </div>
          )}
        </div>
      )}

      {/* 策略调整建议（模型判断 → 强化/弱化哪些因子） */}
      {(claude?.strategy_advice || gpt?.strategy_advice) && (
        <div style={{ fontSize: 12, marginBottom: 8, color: 'var(--muted)' }}>
          <span className="muted">策略调整：</span>
          {claude?.strategy_advice && <div style={{ marginTop: 2 }}>Claude：{claude.strategy_advice}</div>}
          {gpt?.strategy_advice && <div style={{ marginTop: 2 }}>GPT：{gpt.strategy_advice}</div>}
        </div>
      )}

      {/* 必胜候选（业绩验证因子 z-score 组合分 top，只放前 5 名）+ 影子观察胜率 */}
      {wp.length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 8, alignItems: 'center' }}>
          <span className="muted" style={{ fontSize: 12 }}>必胜候选（60日长线）：</span>
          {wp.slice(0, 5).map((w) => (
            <span key={w.ts_code} className="chip" style={{ fontSize: 12 }}>
              {w.rank}. {w.name} <span className="muted">{(w.combo_score ?? 0).toFixed(2)}</span>
            </span>
          ))}
          {so && (
            <span className="muted" style={{ fontSize: 11 }}>
              · 影子观察 {so.samples} 样本
              {so.win_rate != null && ` · 胜率 ${so.win_rate}%`}
              {so.lift != null && ` · 跑赢基准 ${so.lift >= 0 ? '+' : ''}${so.lift}pp`}
            </span>
          )}
        </div>
      )}

      {/* 环境闸门 + 执行层（DSH 自主逻辑①④层） */}
      {wp.length > 0 && (() => {
        const r = wp[0].regime
        const ice = r === '冰点'
        return (
          <div style={{ fontSize: 11, marginBottom: 8, color: ice ? 'var(--e3-fail)' : 'var(--muted)' }}>
            {r && (
              <span>
                环境：{r}
                {ice ? ' → 冰点空仓，候选仅供观察不追' : r === '退潮' ? ' → 退潮期持有（防守型 beta 弱市抗跌）' : ' → 可正常出手'} ·{' '}
              </span>
            )}
            执行：止损 {wp[0].stop_pct ?? '—'}% · 单票 ≤{wp[0].position_cap ?? '—'}% · 持有 60 日
          </div>
        )
      })()}

      {/* 预告方向 chips（只放类型+数量，明细不铺） */}
      {fc && Object.keys(fc.distribution).length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 8, alignItems: 'center' }}>
          <span className="muted" style={{ fontSize: 12 }}>预告方向：</span>
          {Object.entries(fc.distribution).slice(0, 8).map(([t, c]) => (
            <span key={t} className="chip" style={{ color: TYPE_COLOR[t] ?? 'inherit', fontSize: 12 }}>
              {t} {c}
            </span>
          ))}
        </div>
      )}

      {/* 新闻发酵 3 条标题 */}
      {today && today.news.length > 0 && (
        <div style={{ fontSize: 12 }}>
          <span className="muted">新闻发酵：</span>
          {today.news.slice(0, 3).map((n, i) => (
            <div key={i} style={{ marginTop: 3 }}>
              · {n.title}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

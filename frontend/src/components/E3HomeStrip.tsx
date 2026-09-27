import { useEffect, useState } from 'react'
import { api, type LineProgressV2, type LineProgressV2Resp, type LineTargets } from '../api/client'

/**
 * 首屏「三线达标 · 环境」横条（2026-09-11 DSH 立）
 *
 * 背景：E3 仪表盘 v2 原先是"另一个页面 + 导航按钮"，老大打开首页**看不出差别**。
 * 设计稿本就要求「环境总览卡在首屏顶部」——本组件把三线达标进度与环境四态搬到首页首屏。
 *
 * 数据源：`GET /evolution/line-progress-v2`（v2 契约）。
 * 说明：`targets_net/status_net/active_today/position_band` 是 v2 新增字段，
 * client.ts 的接口暂未声明（该文件由另一路维护）→ 此处用本地扩展类型，不做接口破坏性改动。
 */
/** 判据 v2 扩展（短线 2026-09-11 起不设胜率门槛：win_rate_target=null / conditions_total=2） */
type V2Targets = Omit<LineTargets, 'win_rate_target'> & {
  win_rate_target?: number | null
  win_rate_required?: boolean
  conditions_total?: number
  criteria?: string | null
}
type V2Line = Omit<LineProgressV2, 'targets'> & {
  targets: V2Targets
  targets_net?: V2Targets
  status_net?: string
  active_today?: boolean | null
  position_band?: string | null
  metric_source?: string
}
type V2Resp = Omit<LineProgressV2Resp, 'lines'> & { lines: V2Line[] }

const LINE_NAME: Record<string, string> = { short: '短线', mid: '波段', long: '长线' }
/** 胜率轴上限（与 E3 页 bullet 一致，留超出余地） */
const AXIS_MAX = 110
/** 「接近达标」判定：距目标 <5pp */
const NEAR_PP = 5

/** 环境四态 → 语义 tone（冰点=冷青 / 复苏·高潮=红涨 / 退潮=警示金） */
function envTone(state: string | null | undefined): 'cold' | 'up' | 'warn' | 'flat' {
  const s = state ?? ''
  if (/冰/.test(s)) return 'cold'
  if (/退潮/.test(s)) return 'warn'
  if (/复苏|高潮/.test(s)) return 'up'
  return 'flat'
}

function badgeOf(l: V2Line): { key: string; text: string } {
  const t = l.targets_net ?? l.targets
  const state = l.status_net ?? l.status ?? ''
  const wr = l.win_rate
  if (l.insufficient || wr == null) return { key: 'insufficient', text: '样本不足' }
  if (state === 'pass' || t.all_passed) return { key: 'pass', text: '达标' }
  // 判据 v2：无胜率门槛的线不看胜率差，改看"还差几个条件"
  if (t.win_rate_required === false || t.win_rate_target == null) {
    const total = t.conditions_total ?? 2
    return t.passed >= total - 1 ? { key: 'near', text: '接近' } : { key: 'fail', text: '待提升' }
  }
  const target = t.win_rate_target
  if (wr >= target) return { key: 'pass', text: '达标' }
  return target - wr < NEAR_PP ? { key: 'near', text: '接近' } : { key: 'fail', text: '待提升' }
}

function fmt(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

export default function E3HomeStrip({ onOpen }: { onOpen: () => void }) {
  const [data, setData] = useState<V2Resp | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let cancelled = false
    api
      .lineProgressV2()
      .then((d) => {
        if (cancelled) return
        if (d && Array.isArray(d.lines) && d.lines.length > 0) setData(d as unknown as V2Resp)
      })
      .catch(() => {
        // 首页不因这块挂掉：失败静默隐藏（真要看详情进 E3 页，那里有明确错误态）
        if (!cancelled) setFailed(true)
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (failed) {
    // 失败态纪律（判据 c，2026-09-26 DSH 派单）：接口异常必须显式提示，禁静默消失（原反例=本行 return null）
    return (
      <div className="panel panel-spaced" role="alert" style={{ borderColor: 'var(--e3-fail)' }}>
        <span style={{ color: 'var(--e3-fail)' }}>⚠ 三线达标进度获取失败（进化引导页内有明确错误态与重试）</span>
      </div>
    )
  }
  if (!data) return null

  const env = data.env
  const lines = data.lines
  const activeNames = lines.filter((l) => l.active_today).map((l) => LINE_NAME[l.line] ?? l.label)

  return (
    <div className="panel panel-spaced" style={{ borderColor: 'rgba(201,169,98,.35)' }}>
      <div className="panel-title-row" style={{ alignItems: 'center', gap: 'var(--space-3)', flexWrap: 'wrap' }}>
        <h3 className="panel-title" style={{ margin: 0 }}>🎯 三线达标进度</h3>
        {env && (
          <>
            <span className={`e3-env-label e3-env-${envTone(env.current_state)}`}>{env.current_state}</span>
            <span className="e3-env-meta">
              环境样本 {env.samples} 天{env.samples < 20 ? '（仅供参考）' : ''} · 仓位参考{' '}
              <b style={{ color: 'var(--accent-2)' }}>{env.position_band} 成</b>
              {env.as_of ? ` · 数据截至 ${env.as_of}` : ''}
            </span>
            <span className="e3-env-meta">
              今日可出手：
              <b style={{ color: activeNames.length ? 'var(--up)' : 'var(--muted)' }}>
                {activeNames.length ? activeNames.join('、') : '全线不出手'}
              </b>
            </span>
            {/* 口径来源（老大 2026-09-11 拍板「标明口径来源」）：防与回放锁档口径混比 */}
            <span className="e3-env-meta" title={lines[0]?.metric_source ?? ''}>
              口径：<b style={{ color: 'var(--muted-2)' }}>实盘记录（strategy_evolution）</b>
            </span>
          </>
        )}
        <button className="nav-btn" style={{ marginLeft: 'auto' }} onClick={onOpen} title="打开完整仪表盘：成本落差 / 环境矩阵 / 换手自证">
          完整仪表盘 →
        </button>
      </div>

      <div style={{ display: 'flex', gap: 'var(--space-5, 20px)', flexWrap: 'wrap', marginTop: 10 }}>
        {lines.map((l) => {
          const badge = badgeOf(l)
          const wr = l.win_rate ?? 0
          const net = l.targets_net ?? l.targets
          // 判据 v2：短线 target = null（不设胜率门槛）→ 色带/目标竖线不画，避免 NaN
          const target = net.win_rate_target ?? null
          return (
            <div key={l.line} style={{ flex: '1 1 240px', minWidth: 200 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ color: 'var(--fg)', fontWeight: 600 }}>{LINE_NAME[l.line] ?? l.label}</span>
                <span className={`e3-badge e3-badge-${badge.key}`}>{badge.text}</span>
                <span style={{ marginLeft: 'auto', fontFamily: 'var(--font-mono)', fontSize: 'var(--fs-md)' }}>
                  {fmt(l.win_rate)}%
                </span>
              </div>
              {/* 迷你双向标尺：底 = 待提升区，中段 = 接近区，右侧亮段 = 达标区；细竖线 = 目标 */}
              <div
                style={{
                  position: 'relative',
                  height: 10,
                  marginTop: 6,
                  borderRadius: 3,
                  overflow: 'hidden',
                  background: target != null
                    ? `linear-gradient(to right,
                    var(--e3-band-lo) 0%, var(--e3-band-lo) ${((target - NEAR_PP) / AXIS_MAX) * 100}%,
                    var(--e3-band-mid) ${((target - NEAR_PP) / AXIS_MAX) * 100}%, var(--e3-band-mid) ${(target / AXIS_MAX) * 100}%,
                    var(--e3-band-hi) ${(target / AXIS_MAX) * 100}%, var(--e3-band-hi) 100%)`
                    : 'var(--e3-band-lo)',
                }}
              >
                <span
                  style={{
                    position: 'absolute', left: 0, top: 3, height: 4, borderRadius: 2,
                    width: `${Math.max(0, Math.min(100, (wr / AXIS_MAX) * 100))}%`,
                    background: `var(--e3-${badge.key === 'near' ? 'near' : badge.key === 'pass' ? 'pass' : badge.key === 'insufficient' ? 'insufficient' : 'fail'})`,
                  }}
                />
                {target != null && (
                  <span style={{ position: 'absolute', left: `${(target / AXIS_MAX) * 100}%`, top: 0, width: 2, height: 10, background: 'var(--e3-target)' }} />
                )}
              </div>
              <div className="e3-env-meta" style={{ marginTop: 4 }}>
                {target != null ? `目标 ${target}%` : '无胜率门槛（判据 v2）'} · 达标 {net.passed}/
                {net.conditions_total ?? 3} · 成本后 E(R) {fmt(l.er_net, 2)}%
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

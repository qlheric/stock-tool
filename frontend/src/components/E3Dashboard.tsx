import { useEffect, useRef, useState } from 'react'
import * as echarts from 'echarts/core'
import { CustomChart } from 'echarts/charts'
import { CanvasRenderer } from 'echarts/renderers'
import {
  api,
  type LineProgress,
  type LineProgressV2,
  type LineProgressV2Resp,
  type LineTargets,
  type EnvOverview,
  type EnvMatrixRow,
  type StageValidityResp,
} from '../api/client'

// 只注册 bullet 所需：custom series + canvas 渲染器（K 线仍走 lightweight-charts，E3 内不混用）
echarts.use([CustomChart, CanvasRenderer])

/** 三线中文左标签（设计稿 §2.1：短线/波段/长线；后端 label 带 emoji，此处取简洁名） */
const LINE_NAME: Record<string, string> = { short: '短线', mid: '波段', long: '长线' }

/** 达标状态四态（设计稿 §四）：pass 达标金 / near 接近警示金 / fail 待提升红 / insufficient 灰 */
type E3State = 'pass' | 'near' | 'fail' | 'insufficient'

/** 胜率轴上限：留超出余地（设计稿 §2.1） */
const AXIS_MAX = 110
/** 接近阈值：距目标 <5pp（设计稿 §2.2，可配置口径） */
const NEAR_PP = 5

/** 环境四态固定列序（矩阵列 + 总览卡语义色都以此为准） */
const ENV_STATES = ['冰点', '复苏', '高潮', '退潮'] as const
/** 环境态语义 tone：冰点=冷青 / 复苏·高潮=红涨 / 退潮=警示金（设计稿 §3.2，色值全走 token） */
const ENV_TONE: Record<string, 'cold' | 'up' | 'warn'> = { 冰点: 'cold', 复苏: 'up', 高潮: 'up', 退潮: 'warn' }

/** 后端 env_state 口径归一（兼容中文 / cold / freeze 等键，未知原样返回） */
function normalizeEnv(s: string | null | undefined): string {
  const v = (s ?? '').toLowerCase()
  if (/冰|cold|freeze/.test(v)) return '冰点'
  if (/复苏|recover|revive/.test(v)) return '复苏'
  if (/高潮|climax|hot/.test(v)) return '高潮'
  if (/退潮|ebb|recede|retreat/.test(v)) return '退潮'
  return s ?? ''
}

/** v1 → v2 兜底映射：新字段全置 null（成本落差条/换手自证落灰态，不显示假数据） */
function toV2(l: LineProgress): LineProgressV2 {
  return {
    line: l.line,
    label: l.label,
    win_rate: l.win_rate,
    payoff: l.payoff,
    er_gross: null,
    er_net: null,
    cost_impact: null,
    turnover_annual: null,
    annual_cost: null,
    net_annual_return: null,
    avg_ret: l.avg_ret,
    insufficient: l.insufficient,
    targets: l.targets,
    targets_net: l.targets, // v1 无成本字段 → 沿用裸口径，仅兜底不崩
    active_today: null,
    position_band: null,
  }
}

/** 判据 v2 扩展字段（client.ts 由另一路维护，此处本地扩展、不动接口）：
 *  短线线 2026-09-11 起**不设胜率门槛**（`win_rate_target=null`、`conditions_total=2`）→ 相关数学一律先判空。 */
type NetTargets = Omit<LineTargets, 'win_rate_target'> & {
  win_rate_target?: number | null
  win_rate_required?: boolean
  conditions_total?: number
  criteria?: string | null
  gate?: string | null
  criteria_version?: string
}

/** 达标判定用的目标集：**成本后优先**（单 0235/0306：徽章只认成本后） */
function netTargets(l: LineProgressV2): NetTargets {
  return (l.targets_net ?? l.targets) as NetTargets
}

function stateOf(l: LineProgressV2): E3State {
  if (l.insufficient || l.win_rate == null) return 'insufficient'
  const t = netTargets(l)
  // 成本后状态是权威判定：pass 才算达标（裸为正、成本后转负 → 不得显示达标）
  if (t.all_passed) return 'pass'
  // 判据 v2：短线无胜率门槛 → 不能按"胜率差几 pp"分级（v1 的减法在 null 上得 NaN，会让徽章恒为 fail），
  // 改按"还差几个条件"分级。波段/长线仍走原胜率分级。
  if (t.win_rate_required === false || t.win_rate_target == null) {
    const total = t.conditions_total ?? 2
    return t.passed >= total - 1 ? 'near' : 'fail'
  }
  const gap = t.win_rate_target - l.win_rate
  if (gap <= 0 || l.status_net === 'near') return 'near'
  if (gap < NEAR_PP) return 'near'
  return 'fail'
}

/** 读取 :root token 实际色值（ECharts 走 canvas，无法解析 var()，需取计算值）——色值全走 token，不硬编码 */
function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

interface E3Colors {
  bar: Record<E3State, string>
  bandHi: string
  bandMid: string
  bandLo: string
  target: string
  warning: string
}

function readColors(): E3Colors {
  return {
    bar: {
      pass: cssVar('--e3-pass'),
      near: cssVar('--e3-near'),
      fail: cssVar('--e3-fail'),
      insufficient: cssVar('--e3-insufficient'),
    },
    bandHi: cssVar('--e3-band-hi'),
    bandMid: cssVar('--e3-band-mid'),
    bandLo: cssVar('--e3-band-lo'),
    target: cssVar('--e3-target'),
    warning: cssVar('--warning'),
  }
}

function fmtNum(v: number | null, digits = 1): string {
  if (v == null || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}

/** 带符号百分数（+0.3 / -0.7） */
function signed(v: number | null, digits = 1): string {
  if (v == null || Number.isNaN(v)) return '--'
  return `${v > 0 ? '+' : ''}${v.toFixed(digits)}`
}

/** 差距/预警文案（四态均含文案 + 错误三要素，设计稿 §四） */
function hintText(l: LineProgressV2): { text: string; warn: boolean } {
  if (l.insufficient) return { text: '样本 <20，数据不足，暂不评色（积累样本后再看）', warn: false }
  const t = netTargets(l)
  // 判据 v2：短线不设胜率门槛 —— 文案按"条件"表述（勿拿 null 做减法）
  if (t.win_rate_required === false || t.win_rate_target == null) {
    if (t.all_passed) {
      return { text: `已达标（${t.criteria ?? '盈亏比 / 成本后 E(R)'} 同时满足），保持当前节奏`, warn: false }
    }
    const miss = [!t.payoff_ok && '盈亏比 > 1.5', !t.er_ok && '成本后 E(R) > 0'].filter(Boolean).join(' / ')
    return {
      text: `本线不设胜率门槛（判据 v2 · ${t.criteria ?? ''}）：${miss} 未达标 → ${t.passed}/${t.conditions_total ?? 2}`,
      warn: true,
    }
  }
  const gap = t.win_rate_target - (l.win_rate ?? 0)
  if (t.all_passed) return { text: `已达标（成本后三条件同时满足），超目标 ${Math.abs(gap).toFixed(1)}pp，保持当前节奏`, warn: false }
  // 胜率单项达标 ≠ 达标：盈亏比 / E(R) 任一未过都算「接近」（单 0306 三.1 + 锁档口径）
  if (gap <= 0) {
    const miss = [!t.payoff_ok && '盈亏比', !t.er_ok && '成本后 E(R)'].filter(Boolean).join(' / ')
    return { text: `胜率已达目标，但 ${miss} 未达标——三条件需同时满足，暂不算达标`, warn: true }
  }
  if (gap < NEAR_PP) return { text: `接近达标，差 ${gap.toFixed(1)}pp，加把劲`, warn: false }
  return {
    text: `距目标 ${gap.toFixed(1)}pp，照当前节奏期末恐难达标——建议复盘策略或积累样本`,
    warn: true,
  }
}

/** 仓位参考带区间解析（"0~2" / "1-2" / "6-8成" → [start, end]；解析失败返回 null 仅显文本） */
function parseBand(s: string | null | undefined): [number, number] | null {
  const m = (s ?? '').match(/(\d+(?:\.\d+)?)\s*[~\-–—到至]\s*(\d+(?:\.\d+)?)/)
  if (!m) return null
  return [Number(m[1]), Number(m[2])]
}

// ============================================================
// 模块 1：成本后 E(R) 落差条（迷你瀑布，纯 CSS；设计稿 §2）
// ============================================================
function CostWaterfall({ line }: { line: LineProgressV2 }) {
  const { er_gross, er_net, cost_impact } = line
  if (er_gross == null || er_net == null) {
    return <div className="e3-waterfall e3-waterfall-empty">样本不足</div>
  }
  // 转折警示：裸收益 >0 但扣成本后转负（成本吃掉了全部优势）
  const flip = er_gross > 0 && er_net <= 0
  const netPos = er_net > 0
  // 共用标尺 = 三段幅值最大者（迷你空间只标三个数值，不铺满刻度）
  const scale = Math.max(Math.abs(er_gross), Math.abs(cost_impact ?? 0), Math.abs(er_net), 0.01)
  const w = (v: number) => `${Math.max(0, Math.min(100, (Math.abs(v) / scale) * 100))}%`
  const text = flip
    ? '裸收益为正，扣成本后转负——成本吃掉了全部优势'
    : netPos
      ? '扣成本后仍为正，成本可控'
      : '成本后转负'
  return (
    <div className={`e3-waterfall${flip ? ' e3-waterfall-flip' : ''}`}>
      <div className="e3-wf-row">
        <span className="e3-wf-label">裸</span>
        <span className="e3-wf-bar e3-wf-gross" style={{ width: w(er_gross) }} />
        <b className="e3-wf-num">{signed(er_gross)}%</b>
      </div>
      <div className="e3-wf-row">
        <span className="e3-wf-label">成本</span>
        <span className="e3-wf-bar e3-wf-cost" style={{ width: w(cost_impact ?? 0) }} />
        <b className="e3-wf-num e3-wf-costnum">−{fmtNum(Math.abs(cost_impact ?? 0))}%</b>
      </div>
      <div className="e3-wf-row">
        <span className="e3-wf-label">后</span>
        <span className={`e3-wf-bar ${netPos ? 'e3-wf-pos' : 'e3-wf-neg'}`} style={{ width: w(er_net) }} />
        <b className={`e3-wf-num ${netPos ? 'e3-wf-pos' : 'e3-wf-neg'}`}>{signed(er_net)}%</b>
      </div>
      <div className={`e3-wf-text${flip ? ' e3-wf-text-warn' : ''}`}>{text}</div>
    </div>
  )
}

// ============================================================
// 模块 4：换手率·成本自证（紧凑三行；设计稿 §4）
// ============================================================
function TurnoverProof({ line }: { line: LineProgressV2 }) {
  const t = line.turnover_annual
  if (t == null) {
    // 本批后端 turnover_annual 返回 null → 灰态，不显示假数据
    return <div className="e3-turnover e3-turnover-empty">换手率口径待接入</div>
  }
  const cost = line.annual_cost
  const net = line.net_annual_return
  const alert = t > 1000 && (net == null || net <= 0) // 高换手且成本后年化 ≤0
  // 单 0306 三.5：年换手触顶（口径假设 ×250 日 ×20 次 = 5000%）→ 三条线数值雷同，加警示色
  const capped = t >= 5000
  const costGteRet = cost != null && net != null && cost >= net // 成本点 ≥ 收益点 → 条变红
  const max = Math.max(cost ?? 0, net ?? 0, 0.01)
  const pct = (v: number | null) => (v == null ? '0%' : `${Math.max(0, Math.min(100, (v / max) * 100))}%`)
  const text = alert
    ? `年换手 ${fmtNum(t, 0)}%，年化成本约 ${fmtNum(cost)}% 已盖过理论收益——高换手必须自证成本后仍为正`
    : `年换手 ${fmtNum(t, 0)}%，年化成本约 ${fmtNum(cost)}%，成本后年化仍为正`
  return (
    <div className={`e3-turnover${alert ? ' e3-turnover-alert' : ''}${capped ? ' e3-turnover-capped' : ''}`}>
      <div className="e3-to-row">
        <span className="e3-to-label">年换手</span>
        <b className="e3-to-kpi">{capped ? '⚠ ' : ''}{fmtNum(t, 0)}%</b>
      </div>
      <div className="e3-to-row">
        <span className="e3-to-label">成本压力</span>
        <span className={`e3-to-bar${costGteRet ? ' e3-to-bar-alert' : ''}`}>
          <i className="e3-to-cost" style={{ left: pct(cost) }} title={`年化成本 ${fmtNum(cost)}%`} />
          <i className="e3-to-ret" style={{ left: pct(net) }} title={`成本后年化 ${fmtNum(net)}%`} />
        </span>
      </div>
      <div className="e3-to-text">{text}</div>
    </div>
  )
}

// ============================================================
// 单线卡片：bullet（v1 主体）+ 成本落差条 + 换手自证
// ============================================================
function LineCard({ line }: { line: LineProgressV2 }) {
  const chartEl = useRef<HTMLDivElement>(null)
  const state = stateOf(line)
  const winRate = line.win_rate ?? 0
  // 判据 v2：短线 target = null（不设胜率门槛）→ 目标线与色带不画，只留主条
  const target = netTargets(line).win_rate_target ?? null
  const hint = hintText(line)

  useEffect(() => {
    if (!chartEl.current) return
    const colors = readColors()
    const chart = echarts.init(chartEl.current, undefined, { renderer: 'canvas' })

    // 渲染函数：坐标手动映射（无坐标轴，直接铺满 canvas）
    const renderItem = (_params: unknown, api: any) => {
      const w = api.getWidth() as number
      const h = api.getHeight() as number
      const x = (v: number) => Math.max(0, Math.min(w, (v / AXIS_MAX) * w))
      const barH = h / 3 // 主条 ≈ 1/3 容器厚度（设计稿 §2.1）
      const barY = (h - barH) / 2
      const children: any[] = []
      if (target != null) {
        const bandLowEnd = Math.max(0, target - NEAR_PP) // 待提升区与接近区分界
        // 色带 3 段：端到端铺满，低饱和金系明暗（调和方案 9-05 拍板，不铺红绿）
        children.push(
          { type: 'rect', shape: { x: 0, y: 0, width: x(bandLowEnd), height: h }, style: { fill: colors.bandLo } },
          { type: 'rect', shape: { x: x(bandLowEnd), y: 0, width: x(target) - x(bandLowEnd), height: h }, style: { fill: colors.bandMid } },
          { type: 'rect', shape: { x: x(target), y: 0, width: w - x(target), height: h }, style: { fill: colors.bandHi } },
          // 目标线：短垂直线，视觉弱于主条，画在主条下方
          { type: 'line', shape: { x1: x(target), y1: 1, x2: x(target), y2: h - 1 }, style: { stroke: colors.target, lineWidth: 2 } },
        )
      } else {
        // 无胜率门槛（判据 v2）：整条铺"待提升区"底色，不画目标线——避免 null 进入坐标运算变 NaN
        children.push({ type: 'rect', shape: { x: 0, y: 0, width: w, height: h }, style: { fill: colors.bandLo } })
      }
      // 主条：状态色（金/警示金/红/灰）
      children.push({ type: 'rect', shape: { x: 0, y: barY, width: x(winRate), height: barH }, style: { fill: colors.bar[state] } })
      // 期末投影点（照当前节奏平推：line-progress 无日增序列，按当前值平推 ——
      // ponytail: 后端补日增/历史序列后再做真实外推；落到待提升区加警示金描边 = 离轨预警）
      if (state !== 'insufficient') {
        const r = barH / 2 + 1
        children.push({
          type: 'circle',
          shape: { cx: x(winRate), cy: h / 2, r },
          style: {
            fill: colors.bar[state],
            stroke: state === 'fail' ? colors.warning : colors.bar[state],
            lineWidth: state === 'fail' ? 2 : 1,
            opacity: 0.9,
          },
        })
      }
      return { type: 'group', children }
    }

    chart.setOption({
      animation: false, // 淡入交给 CSS（尊重 prefers-reduced-motion）
      // coordinateSystem: 'none'：renderItem 全手绘坐标映射，无 grid/xAxis；缺省 cartesian2d 会报
      // "xAxis '0' not found" 直接抛异常（ErrorBoundary 吞掉 → 面板空白）。9-10 收口修复。
      series: [{ type: 'custom', coordinateSystem: 'none', renderItem, data: [winRate], silent: true }],
    } as echarts.EChartsCoreOption)

    const onResize = () => chart.resize()
    window.addEventListener('resize', onResize)
    return () => {
      window.removeEventListener('resize', onResize)
      chart.dispose()
    }
  }, [winRate, target, state])

  // meta 只认成本后口径（单 0306 三.1：裸为正、成本后转负必须显示未达标）
  const t = netTargets(line)
  const payoffOk = t.payoff_ok
  const erOk = t.er_ok
  const erNet = line.er_net ?? line.avg_ret // v1 兜底
  const gate = line.active_today == null ? null : line.active_today

  return (
    <div className={`e3-row e3-${state}`}>
      <div className="e3-head">
        <span className="e3-label">{LINE_NAME[line.line] ?? line.label}</span>
        <span className={`e3-badge e3-badge-${state}`}>
          {state === 'pass' ? '达标' : state === 'near' ? '接近' : state === 'fail' ? '待提升' : '样本不足'}
        </span>
        {/* 环境闸门按线绑定（单 0235/0306 三.3）：该线在当前环境态可出手/停手 + 自己的仓位额度 */}
        {gate != null && (
          <span className={`e3-gate${gate ? ' e3-gate-on' : ' e3-gate-off'}`}>
            {gate ? '今日可出手' : '今日停手'}
            {line.position_band ? ` · 仓位 ${line.position_band} 成` : ''}
          </span>
        )}
        <span className="e3-value">{fmtNum(line.win_rate)}%</span>
      </div>
      {/* 左：bullet（chart + 刻度） · 右：成本落差条（迷你瀑布） */}
      <div className="e3-body">
        <div className="e3-bullet">
          <div ref={chartEl} className="e3-chart" />
          <div className="e3-scale">
            <span>0%</span>
            <span className="e3-scale-target">
              {target != null ? `目标 ${target}%` : '不设胜率门槛（判据 v2）'}
            </span>
            <span>{AXIS_MAX}%</span>
          </div>
        </div>
        <CostWaterfall line={line} />
      </div>
      <div className="e3-meta">
        <span>
          盈亏比 <b>{fmtNum(line.payoff, 2)}</b>
          <span className={payoffOk ? 'e3-check-ok' : 'e3-check'}> {payoffOk ? '✓' : '✗'}</span>
          <span className="e3-meta-goal">（&gt;{line.targets.payoff_target}）</span>
        </span>
        <span>
          E(R)成本后 <b>{signed(erNet)}%</b>
          <span className={erOk ? 'e3-check-ok' : 'e3-check'}> {erOk ? '✓' : '✗'}</span>
          <span className="e3-meta-goal">（&gt;0{line.er_gross != null ? ` · 成本前 ${signed(line.er_gross)}%` : ''}）</span>
        </span>
        <span>样本 <b>{line.insufficient ? '<20' : '≥20'}</b></span>
        <span>
          达标 {t.passed}/{t.conditions_total ?? 3}
          {t.win_rate_required === false ? '（本线无胜率门槛）' : ''}
        </span>
      </div>
      <TurnoverProof line={line} />
      <div className={`e3-hint${hint.warn ? ' e3-hint-warn' : ''}`}>{hint.text}</div>
    </div>
  )
}

// ============================================================
// 模块 2：环境总览卡（首屏顶部；设计稿 §3.2）
// ============================================================
function EnvCard({ env }: { env: EnvOverview }) {
  const label = normalizeEnv(env.current_state) || '未知'
  const tone = (ENV_TONE as Record<string, 'cold' | 'up' | 'warn' | 'flat'>)[label] ?? 'flat'
  const band = parseBand(env.position_band)
  const insufficient = env.samples < 20
  return (
    <div className="e3-env">
      <div className="e3-env-head">
        <span className={`e3-env-label e3-env-${tone}`}>{label}</span>
        <span className="e3-env-meta">
          环境样本 {env.samples} 天{env.is_active_today ? ' · 今日出手' : ''}
          {env.as_of ? ` · 数据截至 ${env.as_of}` : ''}
        </span>
      </div>
      <div className="e3-env-band">
        <span className="e3-env-band-title">仓位参考</span>
        <span className="e3-env-band-text">{env.position_band} 成</span>
        <div className="e3-env-scale">
          {Array.from({ length: 10 }, (_, i) => (
            <i key={i} className={`e3-env-seg${band && i >= band[0] && i < band[1] ? ' on' : ''}`} />
          ))}
        </div>
        <div className="e3-env-ticks">
          {Array.from({ length: 11 }, (_, i) => (
            <span key={i}>{i}</span>
          ))}
        </div>
      </div>
      {insufficient && (
        <div className="e3-env-note">环境样本不足（仅 {env.samples} 天），判定仅供参考</div>
      )}
      {env.alert && (
        <div className="e3-env-alert">
          <i className="e3-env-dot" />
          {/* 文案由后端按当前态生成（冰点/高潮说错的风险），前端仅在缺省时兜底 */}
          {env.alert_text ||
            `当前${label}期，总仓建议 ${env.position_band} 成；系统今日仍在出手——环境错配是最大亏损源`}
        </div>
      )}
    </div>
  )
}

// ============================================================
// 模块 3：环境 × 三线对照矩阵（3 行 × 4 列，纯 CSS；设计稿 §3.3）
// ============================================================
function cellShade(w: number | null): string {
  if (w == null) return 'lo'
  if (w >= 50) return 'hi'
  if (w >= 40) return 'mid'
  return 'lo'
}

function MatrixCell({ cell, cur }: { cell: EnvMatrixRow | undefined; cur: boolean }) {
  if (!cell || cell.status === 'env-insufficient' || cell.samples < 20) {
    return (
      <td className="e3-cell e3-cell-insuff" title={`样本 ${cell?.samples ?? 0}<20`}>
        —
      </td>
    )
  }
  const shade = cellShade(cell.win_rate)
  const erPos = (cell.er ?? 0) > 0
  return (
    <td className={`e3-cell e3-cell-${shade}${cur ? ' e3-col-cur' : ''}`}>
      <span className="e3-cell-win">{fmtNum(cell.win_rate, 0)}%</span>
      <span className={`e3-cell-er ${erPos ? 'pos' : 'neg'}`}>{signed(cell.er)}</span>
    </td>
  )
}

function EnvMatrix({ matrix, current }: { matrix: EnvMatrixRow[]; current: string }) {
  const cur = normalizeEnv(current)
  const rows = ['short', 'mid', 'long']
  return (
    <div className="e3-matrix">
      <div className="e3-matrix-guide">
        看当前环境列：三线在此列都偏弱 → 环境问题；仅个别线弱 → 策略问题
      </div>
      <table className="e3-matrix-table">
        <thead>
          <tr>
            <th className="e3-matrix-line-head">三线</th>
            {ENV_STATES.map((st) => (
              <th key={st} className={st === cur ? 'e3-col-cur' : ''}>
                {st === cur ? `当前·${st}` : st}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((ln) => (
            <tr key={ln}>
              <td className="e3-matrix-line-head">{LINE_NAME[ln]}</td>
              {ENV_STATES.map((st) => (
                <MatrixCell
                  key={st}
                  cur={st === cur}
                  cell={matrix.find((m) => m.line === ln && normalizeEnv(m.env_state) === st)}
                />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** v2 响应 + 口径来源块（老大 2026-09-11 拍板「标明口径来源」：实盘记录口径 vs 回放锁档口径必须显式区分） */
type V2Sources = {
  metrics?: string
  backtest?: string
  criteria_version?: string
  criteria_note?: string
  as_of?: string | null
}
type V2RespFull = LineProgressV2Resp & { sources?: V2Sources }

/** E3 三线达标仪表盘 v2：环境总览卡 + 三线（bullet+成本落差条+换手自证）+ 环境矩阵 */
export default function E3Dashboard() {
  const [data, setData] = useState<V2RespFull | null>(null)
  const [stage, setStage] = useState<StageValidityResp | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    // v2 优先；接口 404 / lines 缺失或空 → 回退 v1（line-progress）映射，保证页面不崩、新模块落灰态
    const load = async () => {
      try {
        const d = await api.lineProgressV2()
        if (d && Array.isArray(d.lines) && d.lines.length > 0) {
          if (!cancelled) setData(d as V2RespFull)
          return
        }
        const v1 = await api.lineProgress()
        if (!cancelled) setData({ lines: v1.map(toV2), env: null, env_matrix: null })
      } catch {
        try {
          const v1 = await api.lineProgress()
          if (!cancelled) setData({ lines: v1.map(toV2), env: null, env_matrix: null })
        } catch (e: unknown) {
          if (!cancelled) setError(e instanceof Error ? e.message : String(e))
        }
      }
    }
    load()
    return () => {
      cancelled = true
    }
  }, [])

  // 阶段有效性（2026-11-26 加）：独立拉取，失败不影响三线主视图
  useEffect(() => {
    let cancelled = false
    api.stageValidity()
      .then((s) => { if (!cancelled) setStage(s) })
      .catch(() => { /* 静默：旧后端无此端点时页面照常 */ })
    return () => { cancelled = true }
  }, [])

  if (error) return <p className="muted p-3">三线达标进度获取失败：{error}</p>
  if (!data) return <div className="skeleton-block" />

  const { lines, env, env_matrix, sources } = data
  return (
    <div className="e3-dashboard">
      {stage && (() => {
        const ph = stage.current_phase ?? stage.phases[0]
        const st = ph ? stage.phase_stats[ph] : null
        const items = ((ph && stage.data[ph]) || []).filter((x) => x.verdict !== '样本不足').slice(0, 5)
        if (!ph) return null
        return (
          <div className="e3-env-meta" style={{ marginBottom: 12, lineHeight: 1.7 }}>
            <div>
              🎯 阶段有效性（只标注 · 不改选股）：<b>{ph}</b>
              {st?.warning
                ? <span style={{ color: 'var(--warn, #b8860b)' }}> ⚠️ {st.warning}</span>
                : <span className="muted-2"> · 全策略平均胜率 {st?.avg_win_rate ?? '—'}%、均收益 {st?.avg_ret ?? '—'}%</span>}
            </div>
            <div style={{ marginTop: 4 }}>
              {items.map((x) => (
                <span key={x.strategy} style={{ marginRight: 12, whiteSpace: 'nowrap' }}>
                  {x.verdict === '警戒' ? '🔴' : '·'} {x.label} {x.win_rate}%/{x.avg_ret}%
                </span>
              ))}
            </div>
          </div>
        )
      })()}
      {env && <EnvCard env={env} />}
      {lines.map((l) => (
        <LineCard key={l.line} line={l} />
      ))}
      {env && env_matrix && env_matrix.length > 0 && <EnvMatrix matrix={env_matrix} current={env.current_state} />}
      {/* 口径来源（老大 2026-09-11 拍板：必须标明；防与回放锁档口径混比——本夜曾混用被复现质疑） */}
      <div className="e3-env-meta" style={{ marginTop: 14, lineHeight: 1.7 }}>
        <div>
          📐 口径来源：<b style={{ color: 'var(--muted-2)' }}>{sources?.metrics ?? '实盘记录口径 · strategy_evolution'}</b>
        </div>
        <div>🧪 对照口径：{sources?.backtest ?? '回放锁档口径 · 回放引擎'}</div>
        <div>
          📏 判据 <b>{sources?.criteria_version ?? 'v2'}</b>
          {sources?.criteria_note ? `：${sources.criteria_note}` : ''}
          {sources?.as_of ? ` · 数据截至 ${sources.as_of}` : ''}
        </div>
      </div>
    </div>
  )
}

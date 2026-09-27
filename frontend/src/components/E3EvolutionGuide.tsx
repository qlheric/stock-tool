import { useEffect, useMemo, useState } from 'react'
import { api, type LineProgressV2, type LineProgressV2Resp, type LineTargets } from '../api/client'
import '../styles/e3-guide.css'

/**
 * E3「进化引导」UI（2026-09-26 DSH 派单 · 豆包前端岗）
 *
 * 定位：决策辅助（「下一步该干什么」），不是展示层 —— 与 1345 大屏 / 1505 心跳面板等「看得见」的活区分。
 * 五块（缺一不可）：
 *   ① 当前阶段与倒计时（数据源=schedule.md 阶段表，区间为权威口径常量；倒计时=前端本地日期动态计算）
 *   ② 三线差距＋差距归因（真接口 GET /api/v1/evolution/line-progress-v2；归因=样本不够 vs 策略不行）
 *   ③ 下一步动作建议（规则推导，1–3 条可执行动作）
 *   ④ 链路健康灯（回放标签→回放评估→进化主流程 三段通/不通，让「看起来在跑」无处藏身）
 *   ⑤ 口径声明（每个指标可点开见 口径+采集刻+N+样本窗口；没有口径的数字一律不展示）
 *
 * 失败态纪律（判据 c）：接口异常必须显式提示，绝不静默消失（反例=E3HomeStrip.tsx:79-88 已改）。
 * 无口径数字纪律（判据 d）：渲染的每个数值都能回溯到 口径声明 / logs/*.json / 接口字段；
 *   后端未返回的字段（如试验次数 N）一律不渲染数字，只在口径里写明缺口。
 *
 * 边界：只动本文件+样式新文件；不改 E3Dashboard.tsx 既有接口契约；不 git commit。
 */

/* ---------------- ① 阶段表（权威口径=schedule.md 阶段表，DSH 2026-09-26 派单原文） ---------------- */
interface StageDef {
  idx: number
  name: string
  start: string // 含
  end: string // 含；空=无明确结束日
  status: 'done' | 'current' | 'pending'
}
const STAGES: StageDef[] = [
  { idx: 0, name: '基建',     start: '2026-09-01', end: '2026-09-07', status: 'done' },
  { idx: 1, name: '跑量',     start: '2026-09-08', end: '2026-09-21', status: 'done' },
  { idx: 2, name: '提速',     start: '2026-09-22', end: '2026-10-12', status: 'current' },
  { idx: 3, name: '模拟验证', start: '2026-10-13', end: '2026-11-02', status: 'pending' },
  { idx: 4, name: '实盘+ML',  start: '2026-11-01', end: '',           status: 'pending' },
]
/** 当前阶段（若今天落在某段内）；越界时取最近 next */
function currentStage(today: Date): { stage: StageDef; daysToNextCheckpoint: number | null } {
  const cur = STAGES.find((s) => {
    const a = new Date(s.start + 'T00:00:00')
    const b = s.end ? new Date(s.end + 'T23:59:59') : null
    return today >= a && (!b || today <= b)
  })
  if (!cur) return { stage: STAGES[0], daysToNextCheckpoint: null }
  const end = cur.end ? new Date(cur.end + 'T23:59:59') : null
  if (!end) return { stage: cur, daysToNextCheckpoint: null }
  const days = Math.ceil((end.getTime() - today.getTime()) / 86400000)
  return { stage: cur, daysToNextCheckpoint: Math.max(0, days) }
}

/* ---------------- ② 三线（判据 v2 扩展，同 E3HomeStrip 本地类型，不做 client.ts 破坏性改动） ---------------- */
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

/** 三线达标阈值（口径常量=logs/paper_trading_gate.json·LINE_TARGETS + trading_style.py:132-141，DSH 口径层，禁改） */
interface ThresholdDef { win_rate_target?: number | null; payoff_target: number; er: number; criteria: string }
const THRESHOLDS: Record<'short' | 'mid' | 'long', ThresholdDef> = {
  short: { payoff_target: 1.5, er: 0, criteria: 'gate_strict + 盈亏比>1.5 + E(R)>0' },
  mid: { win_rate_target: 0.45, payoff_target: 1.5, er: 0, criteria: '胜率≥45% + 盈亏比>1.5 + E(R)>0' },
  long: { win_rate_target: 0.4, payoff_target: 1.5, er: 0, criteria: '胜率≥40% + 盈亏比>1.5 + E(R)>0' },
} as const
const LINE_NAME: Record<string, string> = { short: '短线', mid: '波段', long: '长线' }

/* ---------------- 回放评估读数（DSH 2026-09-26 补充口径 + 2026-09-27 权威单 · 第二块） ----------------
   数据源=GET /api/v1/evolution/replay-eval（08:25 重载已上线，DSH 实测 200）。
   真形状={data:{status 四态, status_note, reading_generated_at, data_as_of, reading:{window, lines(dict), thresholds}}}。
   无样本（n_test_total=0）必须显示「样本不足」空态、指标位显示 ——，不许显示 0（照后端 status/insufficient 渲染）。
   每个数字可点开见 口径+采集刻+试验次数 N。接口不可达 ⇒ 显式失败态，不渲染占位数字。
   对接口径（r463+DSH 批复）：样本不足判据取 data.status 四态为准 + 并列展示 n_test_total 实数；aggregate 可空是设计（不渲染成 0）；data_as_of 必须并列展示。 */
interface ReplayEvalWindow {
  start: string
  end: string
  days: number
  test_ratio: number
  split_source: string
  train_dates?: string[]
  test_dates?: string[]
}
interface ReplayEvalLineAgg {
  n?: number
  win_rate?: number | null
  payoff?: number | null
  er?: number | null
  hit_rate?: number | null
}
interface ReplayEvalLine {
  line?: string
  label?: string
  n_test_total: number
  passed?: boolean | null
  aggregate?: ReplayEvalLineAgg | null
  aggregate_note?: string | null
  criteria?: string | null
}
interface ReplayEvalReading {
  window?: ReplayEvalWindow
  lines?: Record<string, ReplayEvalLine>
  thresholds?: unknown
  criteria_version?: string
}
interface ReplayEvalData {
  status: string // ok / insufficient / no_reading / unreadable
  status_note?: string
  reading_generated_at?: string | null
  reading_file_mtime?: string | null
  data_as_of?: string | null
  latest_available_date?: string | null
  reading?: ReplayEvalReading | null
}
type ReplayEvalResp = ReplayEvalData
const REPLAY_EVAL_ENDPOINT = '/api/v1/evolution/replay-eval'

type AttribKind = 'pass' | 'insufficient' | 'strategy'
interface LineAttrib {
  kind: AttribKind
  text: string
  detail: string[]
}
function attributionOf(l: V2Line): LineAttrib {
  const t = l.targets_net ?? l.targets
  const state = l.status_net ?? l.status ?? ''
  if (l.insufficient || l.win_rate == null) {
    return { kind: 'insufficient', text: '差距来自「样本不够」', detail: ['样本不足（接口 insufficient 标记，达标判定不可用）', '对策：等回放跑量常驻回填（当前 24 截面 / 120,358 行，来源 schedule.md E2 收口）'] }
  }
  if (state === 'pass' || t.all_passed) {
    return { kind: 'pass', text: '已达标', detail: [t.criteria ?? THRESHOLDS[l.line as 'short' | 'mid' | 'long'].criteria] }
  }
  const th = THRESHOLDS[l.line as 'short' | 'mid' | 'long']
  const detail: string[] = []
  if (th.win_rate_target != null && l.win_rate != null && l.win_rate < th.win_rate_target) {
    detail.push(`胜率 ${l.win_rate.toFixed(1)}% < 目标 ${(th.win_rate_target * 100).toFixed(0)}%（差 ${(th.win_rate_target * 100 - l.win_rate).toFixed(1)}pp）`)
  }
  if (l.payoff != null && th.payoff_target != null && l.payoff < th.payoff_target) {
    detail.push(`盈亏比 ${l.payoff.toFixed(2)} < 目标 ${th.payoff_target.toFixed(1)}`)
  }
  const er = l.er_net ?? l.er_gross
  if (er != null && th.er != null && er <= th.er) {
    detail.push(`E(R) ${er.toFixed(2)}% ≤ 0（成本后口径）`)
  }
  if (detail.length === 0) detail.push('指标已近达标线，待检查点 10-12 判据复核')
  return { kind: 'strategy', text: '差距来自「策略不行」（样本 ≥20 但指标未达标）', detail }
}

/* ---------------- ③ 下一步动作（规则推导；真值=三线状态+链路健康+阶段） ---------------- */
interface Action { text: string }
function rulesOf(lines: V2Line[], links: LinkDef[], stage: StageDef): Action[] {
  const out: Action[] = []
  const anyInsufficient = lines.some((l) => l.insufficient || l.win_rate == null)
  const failing = lines.filter((l) => !l.insufficient && l.win_rate != null && !(l.status_net === 'pass' || (l.targets_net ?? l.targets).all_passed))
  const allPass = lines.length > 0 && !anyInsufficient && failing.length === 0
  if (anyInsufficient) {
    out.push({ text: `补样本：回放跑量转常驻已启动（E2 收口，24 截面 / 120,358 行，2026-08-17~09-17），继续回填至各线样本 ≥20 方可谈达标判定` })
  }
  if (failing.length > 0) {
    const names = failing.map((l) => LINE_NAME[l.line] ?? l.label).join('、')
    const detail = failing.map((l) => attributionOf(l).detail[0]).join('；')
    out.push({ text: `${names}样本已足但指标未达（${detail}）⇒ 换/精简该线因子集或调参（每轮进化 N 记入进化台账 logs/evolution_trials/，见台账引用）` })
  }
  if (!links[1].ok) {
    out.push({ text: '回放评估 job 已定=每周五 21:50（裁定②，后端已有排期）——待后端启用生效，链路「回放标签→评估→进化」评估段才自动吃已回填标签（pct_1d 120,352 等）' })
  }
  if (links[2].partial) {
    out.push({ text: '权重面当前冻结（Phase4 未消费）：待评估通道就绪 + 对应线样本达标后解冻权重面，进化主流程才真正闭环' })
  }
  if (allPass) {
    out.push({ text: `阶段 ${stage.idx} 内三线已达标 ⇒ 进入阶段 3 模拟盘准入核验（样本外回测达标=准入，E3 检查点 10-12 判据）` })
  }
  return out.slice(0, 3)
}

/* ---------------- ④ 链路健康灯（真值=DSH 2026-09-26 实测 + schedule.md E2 收口；禁静默） ---------------- */
interface LinkDef { name: string; tone: 'pass' | 'warn' | 'partial'; ok: boolean; partial: boolean; note: string; src: string }
/** 链路三段真值：代码就位 ≠ 生效（DSH 2026-09-26 补充口径：三段各标通/不通，写明生效状态） */
const LINKS: LinkDef[] = [
  { name: '回放标签', tone: 'pass', ok: true, partial: false, note: '已回填 pct_1d 120,352 / pct_3d 120,340 / pct_5d 120,329 · job replay_label_backfill=交易日 20:20', src: 'DSH 2026-09-26 实测 + DSH 2026-09-27 裁定②' },
  { name: '回放评估', tone: 'warn', ok: false, partial: false, note: '端点 08:25 重载已生效（DSH 实测 200）；job replay_eval=每周五 21:50（未排期生效 · 现仅手动跑 · 2026-09-17 一件读数）', src: 'DSH 2026-09-26 实测 + 2026-09-27 08:25 重载 + 裁定②' },
  { name: '进化主流程', tone: 'partial', ok: true, partial: true, note: '回放跑量常驻在跑（24 截面/120,358 行）；权重面冻结', src: 'schedule.md E2 收口 + DSH 实测' },
]

/* ---------------- 工具 ---------------- */
function fmt(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return '--'
  return v.toFixed(digits)
}
function pad(n: number): string { return n < 10 ? '0' + n : String(n) }

/* ---------------- 口径弹层 ---------------- */
interface MetricDoc { name: string; rows: { k: string; v: string }[] }
function MetricPopover({ doc, onClose }: { doc: MetricDoc; onClose: () => void }) {
  return (
    <div className="e3g-pop" onClick={onClose}>
      <div className="e3g-pop-card" onClick={(e) => e.stopPropagation()} role="dialog" aria-label={doc.name}>
        <div className="e3g-pop-title">{doc.name}</div>
        {doc.rows.map((r) => (
          <div className="e3g-pop-row" key={r.k}>
            <b>{r.k}：</b>
            {r.v}
          </div>
        ))}
        <button className="e3g-pop-close" onClick={onClose}>关闭</button>
      </div>
    </div>
  )
}

/* ---------------- 主组件 ---------------- */
export default function E3EvolutionGuide() {
  const [data, setData] = useState<V2Resp | null>(null)
  const [error, setError] = useState('')
  const [reloadTick, setReloadTick] = useState(0)
  const [doc, setDoc] = useState<MetricDoc | null>(null)
  const [replayEval, setReplayEval] = useState<ReplayEvalResp | null>(null)
  const [replayErr, setReplayErr] = useState('')
  const now = useMemo(() => new Date(), [])
  const { stage, daysToNextCheckpoint } = useMemo(() => currentStage(now), [now])
  const todayStr = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`

  useEffect(() => {
    let cancelled = false
    setError('')
    // 失败态纪律：接口异常显式提示 + 重试；参考 E3Dashboard.tsx:518-534 回退链（v2 → v1 映射）
    const load = async () => {
      try {
        const d = await api.lineProgressV2()
        if (cancelled) return
        if (d && Array.isArray(d.lines) && d.lines.length > 0) { setData(d as V2Resp); return }
        const v1 = await api.lineProgress()
        if (!cancelled) setData({ lines: v1.map((l) => ({ ...l, targets: l.targets as V2Targets } as unknown as V2Line)), env: null, env_matrix: null })
      } catch (e: unknown) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e))
      }
    }
    load()
    // 回放评估读数：GET /api/v1/evolution/replay-eval（08:25 重载已上线）；带鉴权（同 client.ts authHeader 口径），禁裸 fetch
    const loadReplay = async () => {
      try {
        const h: Record<string, string> = {}
        try {
          const t = localStorage.getItem('stockpulse_token')
          if (t) h['Authorization'] = 'Bearer ' + t
        } catch { /* ignore */ }
        const r = await fetch(REPLAY_EVAL_ENDPOINT, { headers: h })
        if (!r.ok) throw new Error('HTTP ' + r.status)
        const body = (await r.json()) as { code: number; msg: string; data: ReplayEvalData | null }
        if (body.code !== 0 || !body.data) throw new Error(body.msg || '接口返回异常')
        if (!cancelled) { setReplayEval(body.data); setReplayErr('') }
      } catch (e: unknown) {
        if (!cancelled) setReplayErr(e instanceof Error ? e.message : String(e))
      }
    }
    loadReplay()
    return () => { cancelled = true }
  }, [reloadTick])

  const lines: V2Line[] = data?.lines ?? []
  const actions = useMemo(() => rulesOf(lines, LINKS, stage), [lines, stage])
  const collectedAt = data && data.env ? (data.env.as_of ?? todayStr) : todayStr

  return (
    <section className="e3g-root" aria-label="进化引导">
      <div className="e3g-head">
        <span className="e3g-title">进化引导 · 下一步该干什么</span>
        <span className="e3g-sub">决策辅助（非展示层）· 采集刻 {todayStr}</span>
      </div>

      {/* 失败态：显式提示，禁静默（判据 c） */}
      {error && (
        <div className="e3g-error" role="alert">
          <span>⚠ 三线差距接口不可达：{error}</span>
          <button onClick={() => setReloadTick((t) => t + 1)}>重试</button>
        </div>
      )}

      <div className="e3g-grid">
        {/* ① 当前阶段与倒计时 */}
        <div className="e3g-card">
          <div className="e3g-card-head">
            <span className="e3g-card-title">当前阶段与倒计时</span>
            <button className="e3g-info" aria-label="阶段口径" onClick={() => setDoc({
              name: '阶段与倒计时口径',
              rows: [
                { k: '口径', v: '阶段区间=schedule.md 阶段表（0 基建 9-01~9-07 / 1 跑量 9-08~9-21 / 2 提速 9-22~10-12 / 3 模拟验证 10-13~11-02 / 4 实盘+ML 11 月起）；DSH 2026-09-26 派单原文' },
                { k: '当前阶段', v: `阶段 ${stage.idx} ${stage.name}（今天 ${todayStr}）` },
                { k: '倒计时', v: daysToNextCheckpoint == null ? '本阶段无明确结束日（阶段 4 起于 11 月）' : `距本阶段检查点（${stage.end}）${daysToNextCheckpoint} 天` },
                { k: '采集刻', v: `${todayStr}（前端本地日期，渲染时计算）` },
                { k: 'N', v: '不适用（日历事实，无试验次数概念）' },
              ],
            })}>i</button>
          </div>
          <div className="e3g-stage-list">
            {STAGES.map((s) => (
              <div className={'e3g-stage ' + s.status} key={s.idx}>
                <span className="e3g-stage-idx">{s.idx}</span>
                <span className="e3g-stage-name">{s.name}</span>
                <span className="e3g-stage-range">{s.start} ~ {s.end || '…'}</span>
              </div>
            ))}
          </div>
          {daysToNextCheckpoint != null && (
            <div className="e3g-countdown">
              <span className="e3g-countdown-num">{daysToNextCheckpoint}</span>
              <span className="e3g-countdown-unit">天后 = 阶段 {stage.idx} 检查点（{stage.end}）</span>
            </div>
          )}
        </div>

        {/* ② 三线差距＋差距归因 */}
        <div className="e3g-card">
          <div className="e3g-card-head">
            <span className="e3g-card-title">三线差距 · 差距归因</span>
            <button className="e3g-info" aria-label="三线口径" onClick={() => setDoc({
              name: '三线差距口径',
              rows: [
                { k: '接口', v: 'GET /api/v1/evolution/line-progress-v2（v2 优先，v1 回退映射，参考 E3Dashboard.tsx:520 回退链）' },
                { k: '达标判据', v: 'logs/paper_trading_gate.json · LINE_TARGETS（trading_style.py:132-141）：短线=盈亏比>1.5+E(R)>0（gate_strict，无胜率门槛）；波段=胜率≥45%+盈亏比>1.5+E(R)>0；长线=胜率≥40%+盈亏比>1.5+E(R)>0；ER_TARGET=0' },
                { k: '样本窗口', v: '每条线独立样本；insufficient=true 表示样本 <20，不作达标判定' },
                { k: '采集刻', v: `${collectedAt}（接口 as_of ?? 渲染日）` },
                { k: '试验次数 N', v: 'N 见进化台账（logs/evolution_trials/）——评估通道只产出 n（样本量），不产出 N；无来源不显示（DSH 2026-09-27 裁定①）' },
              ],
            })}>i</button>
          </div>
          {error ? (
            <div className="e3g-empty">接口不可达（见顶部错误条）——不渲染无来源数字。</div>
          ) : lines.length === 0 ? (
            <div className="e3g-empty">加载中…</div>
          ) : (
            <div className="e3g-lines">
              {lines.map((l) => {
                const att = attributionOf(l)
                const t = l.targets_net ?? l.targets
                const badge = att.kind === 'pass' ? 'pass' : att.kind === 'insufficient' ? 'insufficient' : 'fail'
                const badgeText = att.kind === 'pass' ? '达标' : att.kind === 'insufficient' ? '样本不足' : '待提升'
                return (
                  <div className="e3g-line" key={l.line}>
                    <div className="e3g-line-top">
                      <span className="e3g-line-name">{LINE_NAME[l.line] ?? l.label}</span>
                      <span className={'e3g-badge e3g-badge-' + badge}>{badgeText}</span>
                      {l.position_band ? <span className="e3g-badge">仓位带 {l.position_band} 成</span> : null}
                      <button className="e3g-info" aria-label={'口径-' + l.line} onClick={() => setDoc({
                        name: `${LINE_NAME[l.line] ?? l.label} 差距口径`,
                        rows: [
                          { k: '判据', v: t.criteria ?? THRESHOLDS[l.line as 'short' | 'mid' | 'long'].criteria },
                          { k: '指标读数', v: `胜率 ${fmt(l.win_rate)}% · 盈亏比 ${fmt(l.payoff, 2)} · 成本后 E(R) ${fmt(l.er_net, 2)}%（裸 ${fmt(l.er_gross, 2)}%）` },
                          { k: '归因', v: att.text + (att.detail.length ? '；' + att.detail.join('；') : '') },
                          { k: '样本', v: l.insufficient ? '<20（insufficient，不可决策）' : '≥20（可谈达标判定）' },
                          { k: '采集刻', v: `${collectedAt}（接口）` },
                          { k: 'N', v: 'N 见进化台账（logs/evolution_trials/）——评估通道只产出 n（样本量），不产出 N；无来源不显示（DSH 2026-09-27 裁定①）' },
                        ],
                      })}>i</button>
                    </div>
                    <div className="e3g-metrics">
                      <span className="e3g-metric">胜率 <b>{fmt(l.win_rate)}%</b></span>
                      <span className="e3g-metric">盈亏比 <b>{fmt(l.payoff, 2)}</b></span>
                      <span className="e3g-metric">E(R)净 <b>{fmt(l.er_net, 2)}%</b></span>
                    </div>
                    <div className={'e3g-attrib k-' + att.kind}>{att.text}</div>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        {/* ③ 下一步动作建议 */}
        <div className="e3g-card">
          <div className="e3g-card-head">
            <span className="e3g-card-title">下一步动作建议</span>
            <button className="e3g-info" aria-label="动作口径" onClick={() => setDoc({
              name: '动作建议口径',
              rows: [
                { k: '规则', v: '由三线差距（接口）+ 链路健康（DSH 实测/schedule.md）+ 当前阶段推导；每条动作可回溯到对应读数' },
                { k: '样本线', v: '样本 <20 ⇒ 补回放截面；样本足但指标未达 ⇒ 换因子集/调参；评估未排期 ⇒ 排调度；权重冻结 ⇒ 等评估+样本达标解冻' },
                { k: '采集刻', v: `${todayStr}` },
                { k: 'N', v: 'N 见进化台账（logs/evolution_trials/）——评估通道只产出 n（样本量），不产出 N；无来源不显示（DSH 2026-09-27 裁定①）' },
              ],
            })}>i</button>
          </div>
          <div className="e3g-actions">
            {actions.length === 0 ? (
              <div className="e3g-empty">暂无动作（数据不可达时静候接口恢复）。</div>
            ) : (
              actions.map((a, i) => (
                <div className="e3g-action" key={i}>
                  <span className="e3g-action-num">{i + 1}</span>
                  <span>{a.text}</span>
                </div>
              ))
            )}
          </div>
        </div>

        {/* ④ 链路健康灯 */}
        <div className="e3g-card">
          <div className="e3g-card-head">
            <span className="e3g-card-title">链路健康灯</span>
            <button className="e3g-info" aria-label="链路口径" onClick={() => setDoc({
              name: '链路健康灯口径',
              rows: [
                { k: '口径', v: '三段=回放标签→回放评估→进化主流程；通=自动化就绪 / 黄=未排期或冻结 / 部分=在跑但关键消费冻结' },
                { k: '回放标签', v: '已回填 pct_1d 120,352 / pct_3d 120,340 / pct_5d 120,329（DSH 2026-09-26 实测，logs 巡检）· job replay_label_backfill=交易日 20:20（裁定②只读展示）' },
                { k: '回放评估', v: 'job replay_eval=每周五 21:50（DSH 2026-09-27 裁定②）；当前未排期生效、只手动跑（DSH 2026-09-26 实测）——「看起来在跑」的第一个藏身处' },
                { k: '进化主流程', v: '回放跑量转常驻在跑（24 截面/120,358 行，2026-08-17~09-17，schedule.md E2 收口）；权重面冻结（Phase4 未消费）' },
                { k: '采集刻', v: '2026-09-26（DSH 实测）；回放行数另见 schedule.md E2 收口 / phase4_gate_state.json' },
                { k: 'N', v: '不适用（链路状态，无试验次数）；排期仅只读展示，前端不做排期控件（裁定②）' },
              ],
            })}>i</button>
          </div>
          <div className="e3g-links">
            {LINKS.map((lk) => (
              <div className="e3g-link" key={lk.name}>
                <span className={'e3g-dot ' + lk.tone} aria-hidden="true" />
                <span className="e3g-link-name">{lk.name}</span>
                <span className="e3g-link-note">{lk.note}</span>
              </div>
            ))}
          </div>
        </div>

        {/* 回放评估读数（DSH 2026-09-26 补充口径 · 第二块 · 2026-09-27 权威单接真端点） */}
        <div className="e3g-card">
          <div className="e3g-card-head">
            <span className="e3g-card-title">回放评估读数</span>
            <button className="e3g-info" aria-label="回放评估口径" onClick={() => setDoc({
              name: '回放评估读数口径',
              rows: [
                { k: '数据源', v: 'GET /api/v1/evolution/replay-eval（2026-09-27 08:25 重载上线，DSH 实测 200；只读 logs/replay_eval/replay_eval_<date>.json，不触发重算）' },
                { k: '四态', v: 'data.status ∈ ok / insufficient（无样本）/ no_reading（无读数件）/ unreadable（件坏）；样本不足判据取端点四态为准（r463+DSH 批复），并列展示 n_test_total 实数，n<20 不作出屏判据' },
                { k: '显示', v: '窗口（起止+天数+test_ratio+split_source）+ 逐线 n/胜率/盈亏比/E(R)/是否达标 + thresholds 出处（只作复查不绑定展示）' },
                { k: '空态', v: 'n_test_total=0 ⇒ 「样本不足」，指标位 ——，不许显示 0；aggregate=null 是设计（零/多策略），读 aggregate_note' },
                { k: '新鲜度', v: '主锚=reading_generated_at（件内自记）；reading_file_mtime 仅副位；data_as_of 并列展示（2026-09-17 读数陈旧 10 天已登记）' },
                { k: '失败态', v: '接口异常 ⇒ 显式提示，禁静默，禁占位数字' },
              ],
            })}>i</button>
          </div>
          {replayErr ? (
            <div className="e3g-empty">回放评估读数接口不可达（{replayErr}）——不渲染占位数字。</div>
          ) : !replayEval ? (
            <div className="e3g-empty">加载中…</div>
          ) : replayEval.status === 'no_reading' ? (
            <div className="e3g-empty">回放评估读数不存在（no_reading）——评估任务未产出读数件；最新可用：{replayEval.latest_available_date ?? '无'}。不回落、不编数。</div>
          ) : replayEval.status === 'unreadable' ? (
            <div className="e3g-empty">回放评估读数件损坏（unreadable）：{replayEval.status_note ?? '未知'}。</div>
          ) : (
            (() => {
              const rd = replayEval.reading
              const w = rd?.window
              const linesDict = rd?.lines ?? {}
              const lineKeys = Object.keys(linesDict)
              const statusIsInsufficient = replayEval.status === 'insufficient'
              return (
                <>
                  <div className="e3g-empty">
                    窗口：{w?.start ?? '--'} ~ {w?.end ?? '--'}（{w?.days ?? '--'} 天 · 训练/测试切分：{w ? `test_ratio=${w.test_ratio}（${w.split_source}）` : '--'}）
                    <span className="e3g-meta"> · 数据日期 as_of：{replayEval.data_as_of ?? '--'} · 生成刻：{replayEval.reading_generated_at ?? '--'}</span>
                  </div>
                  {replayEval.status_note && <div className="e3g-empty e3g-note">{replayEval.status_note}</div>}
                  {lineKeys.length === 0 ? (
                    <div className="e3g-empty">无回放评估线记录。</div>
                  ) : (
                    <div className="e3g-lines">
                      {lineKeys.map((k) => {
                        const ln = linesDict[k]
                        const n = ln?.n_test_total ?? 0
                        const noSample = statusIsInsufficient || n === 0
                        const agg = ln?.aggregate
                        return (
                          <div className="e3g-line" key={k}>
                            <div className="e3g-line-top">
                              <span className="e3g-line-name">{LINE_NAME[k] ?? ln?.label ?? k}</span>
                              {noSample ? (
                                <span className="e3g-badge e3g-badge-insufficient">样本不足</span>
                              ) : ln?.passed ? (
                                <span className="e3g-badge e3g-badge-pass">达标</span>
                              ) : (
                                <span className="e3g-badge e3g-badge-fail">待提升</span>
                              )}
                              <button className="e3g-info" aria-label={'口径-replay-' + k} onClick={() => setDoc({
                                name: (LINE_NAME[k] ?? ln?.label ?? k) + ' 回放评估读数口径',
                                rows: [
                                  { k: '窗口', v: `${w?.start ?? '--'} ~ ${w?.end ?? '--'}（${w?.days ?? '--'} 天 · test_ratio=${w?.test_ratio ?? '--'}（${w?.split_source ?? '--'}））` },
                                  { k: '样本', v: n === 0 ? 'n_test_total=0（样本不足，指标不展示）' : 'n_test_total=' + n },
                                  { k: '指标', v: noSample ? '——（样本不足不渲染）' : `胜率 ${fmt(agg?.win_rate ?? null)}% · 盈亏比 ${fmt(agg?.payoff ?? null, 2)} · E(R) ${fmt(agg?.er ?? null, 2)}%` },
                                  { k: '达标', v: ln?.passed == null ? '未判定' : ln?.passed ? '达标' : '未达标' },
                                  { k: 'aggregate 说明', v: ln?.aggregate_note ?? 'aggregate 聚合数（可空=零/多策略）' },
                                  { k: 'thresholds 出处', v: 'logs/paper_trading_gate.json · LINE_TARGETS（trading_style.py:132-141）；本块只作复查出处不绑定展示' },
                                  { k: '采集刻', v: `${replayEval.reading_generated_at ?? '--'}（reading_generated_at 主锚，件内自记）` },
                                  { k: '试验次数 N', v: 'N 见进化台账（logs/evolution_trials/）——评估通道只产出 n（样本量），不产出 N；无来源不显示（DSH 2026-09-27 裁定①）' },
                                ],
                              })}>i</button>
                            </div>
                            <div className="e3g-metrics">
                              <span className="e3g-metric">n <b>{noSample ? '——' : n}</b></span>
                              <span className="e3g-metric">胜率 <b>{noSample ? '——' : fmt(agg?.win_rate ?? null)}%</b></span>
                              <span className="e3g-metric">盈亏比 <b>{noSample ? '——' : fmt(agg?.payoff ?? null, 2)}</b></span>
                              <span className="e3g-metric">E(R) <b>{noSample ? '——' : fmt(agg?.er ?? null, 2)}%</b></span>
                            </div>
                            {ln?.aggregate_note && <div className="e3g-attrib k-insufficient">{ln.aggregate_note}</div>}
                          </div>
                        )
                      })}
                    </div>
                  )}
                </>
              )
            })()
          )}
        </div>

        {/* ⑤ 口径声明（总入口） */}
        <div className="e3g-card">
          <div className="e3g-card-head">
            <span className="e3g-card-title">口径声明</span>
            <button className="e3g-info" aria-label="口径总声明" onClick={() => setDoc({
              name: '口径总声明',
              rows: [
                { k: '铁律', v: '面板渲染的每个数值都可回溯：接口字段 / logs/*.json 机读件 / schedule.md 阶段表 / 前端本地日期；没有口径的数字一律不展示' },
                { k: '接口', v: 'GET /api/v1/evolution/line-progress-v2（三线差距）；阶段表=schedule.md 权威口径' },
                { k: '机读件', v: 'logs/paper_trading_gate.json（达标阈值）；logs/phase4_gate_state.json（Phase4 门槛，632 组/2157 行/ge_threshold=5 口径 B）；schedule.md E2 收口（回放 24 截面/120,358 行）' },
                { k: '链路真值', v: 'DSH 2026-09-26 实测（回放标签已回填 120,352/120,340/120,329；评估只手动跑；权重面冻结）' },
                { k: '试验次数 N', v: 'N 见进化台账（logs/evolution_trials/）——评估通道只产出 n（样本量），不产出 N；无来源不显示（DSH 2026-09-27 裁定①）' },
                { k: '采集刻', v: `${todayStr}（本面板渲染日）` },
              ],
            })}>i</button>
          </div>
          <div className="e3g-empty">每个指标旁的 <button className="e3g-info" style={{ verticalAlign: 'middle' }} onClick={() => setDoc({ name: '提示', rows: [{ k: '用法', v: '点击任意 i 图标，展开该指标的口径 + 采集刻 + N + 样本窗口。' }] })}>i</button> 均可点开见口径。</div>
        </div>
      </div>

      {doc && <MetricPopover doc={doc} onClose={() => setDoc(null)} />}
    </section>
  )
}
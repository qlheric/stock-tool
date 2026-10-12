import { useRef } from 'react'

/**
 * 红客观察视图（L0 主屏 + 4 条 L1）外框组件。
 *
 * 【为什么用 iframe，而不是把原型拆成 JSX】
 * 豆包交付的 5 件原型是「内联真数 + DOM 渲染脚本」的自包含单文件：
 * 中央因果环由脚本 `document.getElementById('radar')` 动态生成 SVG，事件流也是脚本渲染。
 * 拆成 JSX 必须重写这些脚本（且 React 不执行 dangerouslySetInnerHTML 里的 <script>），
 * 风险大、今晚交不了，更会把 DSH 已验收的六闸门（自包含/首屏/空态/字号）改坏。
 * iframe 让原文件**逐字保留**：量具跑原文件 = 跑应用里真正显示的东西。
 * 代价：样式与路由被 iframe 隔离 ⇒ 由 React 侧补「经典视图 / 返回」通道。
 * 原型自身的 L0↔L1 导航用的是相对文件名（`2026-09-20-recon-view-*.html`），
 * 与 public/redcon/ 下文件名一致 ⇒ **HTML 一字节未改**即可互通。
 */

const DIR = '/redcon/'

export const REDCON_L0 = '2026-09-21-bigscreen-L0-stock-v7-dsh.html'

export const REDCON_L1 = {
  events: '2026-09-20-recon-view-L1-events-doubao.html',
  taskchain: '2026-09-20-recon-view-L1-taskchain-doubao.html',
  decisions: '2026-09-20-recon-view-L1-decisions-doubao.html',
  research: '2026-09-20-recon-view-L1-research-doubao.html',
  // 2026-10-12 DSH 加：风控心跳面板（R1）——「系统还活着吗」仪表，与今日作战同族独立件。
  // 落点依据：设计件 `2026-09-23-r1-risk-heartbeat-design-doubao.md` §5「方案 A 独立件」（否决 B 语义混排 / C 1MB 三维件改造）。
  // 走同一 iframe 通道 ⇒ v7 主大屏（1.07MB）**一字节未动**。
  heartbeat: '2026-10-12-bigscreen-risk-heartbeat-dsh.html',
} as const

export type L1Key = keyof typeof REDCON_L1

/** 文件名 → URL query 里的视图名（供 iframe 内导航后回写地址栏）。 */
const FILE_TO_VIEW: Record<string, string> = {
  [REDCON_L0]: 'l0',
  ...Object.fromEntries(Object.entries(REDCON_L1).map(([k, f]) => [f, k])),
}

type Props = {
  file: string
  /** 当前是否为 L0 主屏（是则不再显示「← L0 主屏」） */
  isHome: boolean
  onHome: () => void
  /** 回经典首页（MarketOverview，20 页入口的集散地 —— 保证老页面照旧可达） */
  onClassic: () => void
  /** 2026-10-12 DSH 加：跳到「风控心跳」面板（老大令「在大屏界面顶端也加一个按键」）——
   *  放在**外框**顶栏，于是任何 redcon 视图上都在手边，且完全不碰 1.07MB 的 v7 三维件。 */
  onHeartbeat?: () => void
}

export default function RedconFrame({ file, isHome, onHome, onClassic, onHeartbeat }: Props) {
  const ref = useRef<HTMLIFrameElement>(null)
  const onHeartbeatView = file === REDCON_L1.heartbeat

  // iframe 内点原型自带的链接会换页，但 React 侧不知情。
  // onLoad 时读当前帧内页名回写 URL，刷新/后退/分享才不丢位置（同源，可读 contentWindow.location）。
  const syncUrl = () => {
    try {
      const name = ref.current?.contentWindow?.location.pathname.split('/').pop() || ''
      const key = FILE_TO_VIEW[name]
      if (!key) return
      const u = new URL(window.location.href)
      u.searchParams.set('view', key)
      window.history.replaceState(null, '', u.toString())
    } catch {
      /* 帧未就绪或跨域：忽略，不影响显示 */
    }
  }

  return (
    <div style={{ position: 'fixed', inset: 0, display: 'flex', flexDirection: 'column', background: '#03060c' }}>
      <div
        style={{
          height: 44,
          flex: '0 0 44px',
          display: 'flex',
          alignItems: 'center',
          gap: 12,
          padding: '0 14px',
          background: '#0a0e14',
          borderBottom: '1px solid #1c2733',
          color: '#8fb3c9',
          font: '12px/1.4 ui-monospace,Consolas,monospace',
        }}
      >
        <span style={{ color: '#3fd0c9', letterSpacing: 1 }}>REDCON OBS</span>
        {!isHome && (
          <button type="button" onClick={onHome} style={BTN}>
            ← L0 主屏
          </button>
        )}
        <span style={{ marginLeft: 'auto', opacity: 0.6 }}>{file}</span>
        {onHeartbeat && !onHeartbeatView && (
          <button
            type="button"
            onClick={onHeartbeat}
            title="风控心跳：系统还活着吗（P0–P4 判据 · 静默失灵一眼可见）"
            style={{ ...BTN, borderColor: '#1d5f6b', color: '#7fe3d8' }}
          >
            ⛨ 风控心跳
          </button>
        )}
        <button type="button" onClick={onClassic} style={BTN}>
          经典视图（大盘）
        </button>
      </div>
      <iframe
        ref={ref}
        key={file}
        src={DIR + file}
        title="红客观察视图"
        onLoad={syncUrl}
        style={{ flex: 1, width: '100%', border: 0, display: 'block' }}
      />
    </div>
  )
}

const BTN: React.CSSProperties = {
  background: '#101a24',
  border: '1px solid #1c2733',
  color: '#8fb3c9',
  padding: '4px 10px',
  borderRadius: 4,
  cursor: 'pointer',
  font: 'inherit',
}

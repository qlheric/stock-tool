import type { CSSProperties } from 'react'
import type { Temperature } from '../api/client'

/**
 * 市场温度计：灼热火焰版。
 * - 半圆仪表盘，进度弧用火焰渐变（暗红→橙→亮黄→白热）
 * - 温度越高火焰越剧烈：发光脉动 + 热浪光晕动画
 * - 中心温度数字带灼热光晕，随温度改变强度
 */
export default function TempGauge({ temp }: { temp: Temperature }) {
  const score = temp.score
  // 火焰配色：低温暗红 → 高温白热
  const flame = {
    low: '#7a2d1e',
    mid: '#e8501a',
    high: '#ff9a3c',
    hot: '#ffd98a',
  }

  // 灼热强度（0~1）：分数越高越热
  const heat = Math.min(1, Math.max(0, (score - 20) / 80))
  const heatStyle = {
    '--heat': heat.toFixed(2),
  } as CSSProperties

  // 半圆仪表：0~180 度
  const angle = (score / 100) * 180
  const r = 78
  const cx = 100
  const cy = 100
  const rad = (angle * Math.PI) / 180
  const endX = cx + r * Math.cos(Math.PI - rad)
  const endY = cy - r * Math.sin(Math.PI - rad)

  const uid = `flame-${Math.round(score)}`

  return (
    <div className="gauge-wrap gauge-hot" style={heatStyle}>
      <svg viewBox="0 0 200 120" className="gauge">
        <defs>
          <linearGradient id={`${uid}-arc`} x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor={flame.low} />
            <stop offset="45%" stopColor={flame.mid} />
            <stop offset="75%" stopColor={flame.high} />
            <stop offset="100%" stopColor={flame.hot} />
          </linearGradient>
        </defs>
        {/* 背景弧：深炭色 */}
        <path d="M 22 100 A 78 78 0 0 1 178 100" fill="none" stroke="#26201a" strokeWidth="12" strokeLinecap="round" />
        {/* 热浪光晕（温度越高越亮） */}
        <path
          d={`M 22 100 A 78 78 0 0 1 ${endX} ${endY}`}
          fill="none"
          stroke={flame.mid}
          strokeWidth="20"
          strokeLinecap="round"
          opacity={0.18 + heat * 0.25}
          style={{ filter: 'blur(6px)', animation: `heat-pulse ${2.2 - heat * 1.1}s ease-in-out infinite` }}
        />
        {/* 进度弧：火焰渐变 */}
        <path
          d={`M 22 100 A 78 78 0 0 1 ${endX} ${endY}`}
          fill="none"
          stroke={`url(#${uid}-arc)`}
          strokeWidth="12"
          strokeLinecap="round"
          style={{
            filter: `drop-shadow(0 0 ${4 + heat * 8}px ${flame.high})`,
            animation: 'heat-pulse 2s ease-in-out infinite',
          }}
        />
      </svg>
      <div className="gauge-center">
        <div className="gauge-score gauge-score-hot" style={{ color: heat > 0.6 ? '#ffd98a' : '#ff9a3c' }}>
          {score.toFixed(1)}
        </div>
        <div className="gauge-label">{temp.label}</div>
      </div>
      <div className="gauge-scale">
        <span>防守</span>
        <span>震荡</span>
        <span>进攻</span>
      </div>
      <div className="gauge-detail">
        <span>指数 {temp.detail.index_score.toFixed(0)}</span>
        <span>家数 {temp.detail.breadth_score.toFixed(0)}</span>
        <span>涨跌停 {temp.detail.limit_score.toFixed(0)}</span>
        <span>活跃 {temp.detail.activity_score.toFixed(0)}</span>
      </div>
    </div>
  )
}

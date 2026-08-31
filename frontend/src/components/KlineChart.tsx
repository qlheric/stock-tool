import { useEffect, useRef, useState } from 'react'
import {
  createChart,
  ColorType,
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  type HistogramData,
  type LineData,
  type UTCTimestamp,
} from 'lightweight-charts'
import type { IndicatorRow, Kline } from '../api/client'

/** 指标行索引：trade_date -> row */
function indexByDate(rows: IndicatorRow[]): Map<string, IndicatorRow> {
  return new Map(rows.map((r) => [r.trade_date, r]))
}

function toTs(date: string): UTCTimestamp {
  return (Date.parse(date) / 1000) as UTCTimestamp
}

type MainIndicator = 'ma' | 'ema' | 'boll' | 'none'
type SubIndicator = 'vol' | 'macd' | 'kdj' | 'rsi'

const MAIN_LABELS: Record<MainIndicator, string> = {
  ma: 'MA均线',
  ema: 'EMA',
  boll: 'BOLL',
  none: '裸K',
}

const SUB_LABELS: Record<SubIndicator, string> = {
  vol: '成交量',
  macd: 'MACD',
  kdj: 'KDJ',
  rsi: 'RSI',
}

const NO_PRICE_LINE = { priceLineVisible: false, lastValueVisible: false } as const

export default function KlineChart({ klines, indicators }: { klines: Kline[]; indicators: IndicatorRow[] }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<ReturnType<typeof createChart> | null>(null)
  const [main, setMain] = useState<MainIndicator>('ma')
  const [sub, setSub] = useState<SubIndicator>('macd')

  // 单 effect 统一管理 chart 生命周期：主图 + 副图一次重建，
  // cleanup 仅 chart.remove()，避免 StrictMode 下多 effect cleanup 竞争导致
  // "Assertion failed: Invalid pane index" 崩溃。
  useEffect(() => {
    if (!containerRef.current) return
    const container = containerRef.current
    const chart = createChart(container, {
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: '#6b7a90',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: 'rgba(90,120,160,0.08)' },
        horzLines: { color: 'rgba(90,120,160,0.08)' },
      },
      rightPriceScale: { borderColor: 'rgba(90,120,160,0.2)' },
      timeScale: { borderColor: 'rgba(90,120,160,0.2)', timeVisible: false },
      crosshair: {
        mode: 0,
        vertLine: { color: '#6ba8e8', width: 1, style: 3 },
        horzLine: { color: '#6ba8e8', width: 1, style: 3 },
      },
      height: 460,
    })
    chartRef.current = chart

    const idx = indexByDate(indicators)

    // ---- 主图：蜡烛 + 叠加指标 ----
    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#e85d6e',
      downColor: '#2dd4a0',
      borderUpColor: '#e85d6e',
      borderDownColor: '#2dd4a0',
      wickUpColor: '#e85d6e',
      wickDownColor: '#2dd4a0',
    })
    candleSeries.setData(
      klines.map((k) => ({
        time: toTs(k.trade_date),
        open: k.open,
        high: k.high,
        low: k.low,
        close: k.close,
      })),
    )

    const addLine = (key: keyof IndicatorRow, color: string, width: 1 | 2 | 3 | 4 = 1) => {
      const data: LineData[] = klines
        .map((k) => {
          const row = idx.get(k.trade_date)
          const v = row?.[key]
          if (typeof v !== 'number' || Number.isNaN(v)) return null
          return { time: toTs(k.trade_date), value: v }
        })
        .filter((d) => d !== null) as LineData[]
      if (!data.length) return
      const s = chart.addSeries(LineSeries, { color, lineWidth: width, ...NO_PRICE_LINE })
      s.setData(data)
    }

    if (main === 'ma') {
      addLine('ma5', '#e8a84d')
      addLine('ma10', '#c9a962')
      addLine('ma20', '#6ba8e8')
      addLine('ma60', '#c9a962')
    } else if (main === 'ema') {
      addLine('ema12', '#e8a84d')
      addLine('ema26', '#6ba8e8')
    } else if (main === 'boll') {
      addLine('boll_upper', 'rgba(150,170,200,0.4)', 1)
      addLine('boll_mid', 'rgba(150,170,200,0.55)', 1)
      addLine('boll_lower', 'rgba(150,170,200,0.4)', 1)
    }

    // ---- 副图：随 sub 切换 ----
    const pane = chart.addPane()
    const paneIndex = pane.paneIndex()
    const line = (color: string) => chart.addSeries(LineSeries, { color, lineWidth: 1, ...NO_PRICE_LINE }, paneIndex)
    const hist = (color: string) => chart.addSeries(HistogramSeries, { color }, paneIndex)

    if (sub === 'vol') {
      const v = hist('rgba(107,168,232,0.4)')
      v.setData(
        klines.map((k) => ({
          time: toTs(k.trade_date),
          value: k.vol,
          color: k.close >= k.open ? 'rgba(232,93,110,0.5)' : 'rgba(45,212,160,0.5)',
        })),
      )
    } else if (sub === 'macd') {
      const h = hist('#ff9f43')
      const histData: HistogramData[] = klines
        .map((k) => {
          const v = idx.get(k.trade_date)?.macd
          if (typeof v !== 'number' || Number.isNaN(v)) return null
          return { time: toTs(k.trade_date), value: v, color: v >= 0 ? '#e85d6e' : '#2dd4a0' }
        })
        .filter((d) => d !== null) as HistogramData[]
      h.setData(histData)
      const dif = line('#e8a84d')
      const dea = line('#6ba8e8')
      dif.setData(
        klines
          .map((k) => {
            const v = idx.get(k.trade_date)?.macd_dif
            return typeof v === 'number' ? { time: toTs(k.trade_date), value: v } : null
          })
          .filter((d) => d !== null) as LineData[],
      )
      dea.setData(
        klines
          .map((k) => {
            const v = idx.get(k.trade_date)?.macd_dea
            return typeof v === 'number' ? { time: toTs(k.trade_date), value: v } : null
          })
          .filter((d) => d !== null) as LineData[],
      )
    } else if (sub === 'kdj') {
      const k = line('#e8a84d')
      const d = line('#6ba8e8')
      const j = line('#c9a962')
      k.setData(
        klines
          .map((x) => {
            const v = idx.get(x.trade_date)?.kdj_k
            return typeof v === 'number' ? { time: toTs(x.trade_date), value: v } : null
          })
          .filter((d) => d !== null) as LineData[],
      )
      d.setData(
        klines
          .map((x) => {
            const v = idx.get(x.trade_date)?.kdj_d
            return typeof v === 'number' ? { time: toTs(x.trade_date), value: v } : null
          })
          .filter((d) => d !== null) as LineData[],
      )
      j.setData(
        klines
          .map((x) => {
            const v = idx.get(x.trade_date)?.kdj_j
            return typeof v === 'number' ? { time: toTs(x.trade_date), value: v } : null
          })
          .filter((d) => d !== null) as LineData[],
      )
    } else if (sub === 'rsi') {
      const r6 = line('#e8a84d')
      const r14 = line('#6ba8e8')
      r6.setData(
        klines
          .map((x) => {
            const v = idx.get(x.trade_date)?.rsi6
            return typeof v === 'number' ? { time: toTs(x.trade_date), value: v } : null
          })
          .filter((d) => d !== null) as LineData[],
      )
      r14.setData(
        klines
          .map((x) => {
            const v = idx.get(x.trade_date)?.rsi14
            return typeof v === 'number' ? { time: toTs(x.trade_date), value: v } : null
          })
          .filter((d) => d !== null) as LineData[],
      )
      const h70 = line('rgba(232,93,110,0.3)')
      const h30 = line('rgba(45,212,160,0.3)')
      h70.setData(klines.map((x) => ({ time: toTs(x.trade_date), value: 70 })))
      h30.setData(klines.map((x) => ({ time: toTs(x.trade_date), value: 30 })))
    }

    chart.timeScale().fitContent()

    return () => {
      chart.remove()
      chartRef.current = null
    }
  }, [klines, indicators, main, sub])

  return (
    <div className="chart-wrap">
      <div className="chart-tabs">
        {(Object.keys(MAIN_LABELS) as MainIndicator[]).map((m) => (
          <button key={m} className={`chart-tab ${main === m ? 'active' : ''}`} onClick={() => setMain(m)}>
            {MAIN_LABELS[m]}
          </button>
        ))}
        <span className="chart-tab-divider" />
        {(Object.keys(SUB_LABELS) as SubIndicator[]).map((s) => (
          <button key={s} className={`chart-tab ${sub === s ? 'active' : ''}`} onClick={() => setSub(s)}>
            {SUB_LABELS[s]}
          </button>
        ))}
      </div>
      <div ref={containerRef} className="kline-container" />
    </div>
  )
}

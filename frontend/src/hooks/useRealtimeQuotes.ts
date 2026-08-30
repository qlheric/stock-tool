import { useEffect, useState } from 'react'
import { api } from '../api/client'

/** A股交易时段判定（工作日 9:30-15:00） */
export function isTradingTime(): boolean {
  const now = new Date()
  const day = now.getDay()
  const t = now.getHours() * 60 + now.getMinutes()
  return day >= 1 && day <= 5 && t >= 570 && t <= 900
}

/** 主页 7 指数的 6 位代码 → 带前缀 key（区分 sh000001 指数 vs sz000001 平安银行） */
export const INDEX_PREFIX: Record<string, string> = {
  '000001': 'sh000001',
  '399001': 'sz399001',
  '399006': 'sz399006',
  '000688': 'sh000688',
  '000300': 'sh000300',
  '000016': 'sh000016',
  '000905': 'sh000905',
}

/** 去市场前缀 → 6 位代码（与腾讯 qt 返回的 code6 对齐） */
export function stripPrefix(s: string): string {
  return s.replace(/^[a-z]{2}/i, '')
}

/** 实时覆盖补丁 */
export interface RtPatch {
  close: number | null
  pct_chg: number | null
}

/**
 * 盘中 2s 实时滚动：批量拉腾讯 qt 报价，按 6 位 symbol 返回 {close, pct_chg} 覆盖映射。
 * - 交易日 9:30-15:00 内每 2s 拉取；盘外自动停止（不发请求）
 * - symbols 可为 6 位或带 sh/sz 前缀（前缀原样传给后端以区分 sh000001/sz000001）
 * - 返回 map 以 6 位代码为 key；渲染处用 stripPrefix(item.symbol) 取
 * - symbols 为空或 enabled=false 时不轮询；单次失败静默
 */
export function useRealtimeQuotes(
  symbols: string[],
  options?: { enabled?: boolean; intervalMs?: number }
): Record<string, RtPatch> {
  const [map, setMap] = useState<Record<string, RtPatch>>({})
  const enabled = options?.enabled ?? true
  const intervalMs = options?.intervalMs ?? 2000
  // 稳定化：仅当列表内容变化时重建轮询；请求原样传（保留前缀）
  const key = symbols
    .map((s) => s.trim())
    .filter((s) => /^([a-z]{2})?\d{6}$/i.test(s))
    .join(',')

  useEffect(() => {
    if (!enabled || !key) return
    let active = true
    let currentKey = key
    const timer = setInterval(async () => {
      if (!isTradingTime()) return
      if (!active || currentKey !== key) return
      try {
        const data = await api.realtimeQuotes(currentKey)
        if (!active || currentKey !== key) return
        const next: Record<string, RtPatch> = {}
        for (const q of data.quotes) {
          if (q.close != null || q.pct_chg != null) {
            next[q.symbol] = { close: q.close, pct_chg: q.pct_chg }
          }
        }
        setMap(next)
      } catch {
        /* 静默 */
      }
    }, intervalMs)
    return () => {
      active = false
      currentKey = ''
      clearInterval(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled, intervalMs])

  return map
}

/** 单个代码的实时覆盖（个股页/速查卡用，按需取 2s 滚动） */
export function useRealtimeQuote(
  code: string,
  options?: { enabled?: boolean }
): RtPatch | null {
  const map = useRealtimeQuotes(code ? [code] : [], options)
  return map[stripPrefix(code)] ?? null
}

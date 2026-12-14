/** 后端 API 客户端与类型定义 */

export interface IndexQuote {
  code: string
  name: string
  close: number
  change: number
  pct_chg: number
  open: number
  high: number
  low: number
  volume: number
  amount: number
}

export interface Breadth {
  up: number
  down: number
  flat: number
  limit_up: number
  limit_down: number
  suspended: number
  // F10 fix: activity 可为 null（乐咕无历史源时按裁定取 NULL，宁缺毋滥）——渲染端 null ⇒ '--'，严禁 0%
  activity: number | null
  stat_time: string
}

export interface Temperature {
  score: number
  level: string
  label: string
  detail: {
    index_score: number
    breadth_score: number
    limit_score: number
    activity_score: number
  }
}

export interface Overview {
  indexes: IndexQuote[]
  breadth: Breadth
  temperature: Temperature
  /** 今日是否交易日（非交易日主页显示"非交易日"而非过期行情，2026-08-29） */
  is_trade_day?: boolean
  /** 最近一个交易日（YYYY-MM-DD） */
  trade_date?: string
  /** 下一交易日（YYYY-MM-DD） */
  next_trade_date?: string
  ts: string
}

export interface MarketItem {
  item_name: string
  trade_date: string
  close: number
  pct_chg: number | null
  change?: number | null
  source?: string
}

export interface FuturesItem {
  trade_date: string
  close: number
  basis: number
  premium_rate: number
  open_interest: number
}

export interface External {
  market: Record<string, MarketItem>
  futures: Record<string, FuturesItem>
  ts?: string
  source?: string
  update_time?: string
}

export interface StockInfo {
  ts_code: string
  symbol: string
  name: string
  industry: string
  market: string
  list_date: string
  pct_chg?: number | null
  close?: number | null
}

export interface Kline {
  trade_date: string
  open: number
  high: number
  low: number
  close: number
  vol: number
  amount: number
  pct_chg: number | null
}

export interface IndicatorRow {
  trade_date: string
  ma5: number | null
  ma10: number | null
  ma20: number | null
  ma60: number | null
  ema12: number | null
  ema26: number | null
  boll_mid: number | null
  boll_upper: number | null
  boll_lower: number | null
  macd_dif: number | null
  macd_dea: number | null
  macd: number | null
  kdj_k: number | null
  kdj_d: number | null
  kdj_j: number | null
  rsi6: number | null
  rsi14: number | null
  atr: number | null
  vol_ratio: number | null
  obv: number | null
}

export interface FundDeal {
  trade_time: string
  price: number
  vol: number
  amount: number
  deal_type: string
}

export interface MarginRow {
  trade_date: string
  margin_balance: number
  margin_buy: number
  short_balance: number
}

export interface TrendPeriod {
  state: string
  strength: number
  close?: number
  ma20?: number | null
}

export interface TrendResonance {
  label: string
  level: number
  desc: string
}

export interface Trend {
  daily: TrendPeriod
  weekly: TrendPeriod
  monthly: TrendPeriod
  resonance: TrendResonance
}

export interface SearchResult {
  ts_code: string
  symbol: string
  name: string
  industry: string
}

export interface HorizonInfo {
  key: string // short / short_mid / mid / mid_long / long
  label: string // 短线 / 波段/中线 / 长线 ...
  advice: string
}

export interface Strategy {
  id: string
  name: string
  desc: string
  conditions: string[]
  horizon?: HorizonInfo
}

export interface ScreenerResult {
  ts_code: string
  symbol: string
  name: string
  industry: string
  close: number
  pct_chg: number
  trade_date: string
  hits: string[]
  score: number
  // 深度精选字段
  refine_score?: number
  signal_score?: number
  direction?: string
  confidence?: string
  trend_label?: string
  reasons?: string[]
  board?: string
  why_pick?: string[]
}

export interface ScreenerResp {
  strategy: string
  results: ScreenerResult[]
  total: number
  scanned: number
  preliminary_count?: number
  horizon?: HorizonInfo
  ts: string
}

export interface IndustryInfo {
  industry: string
  count: number
}

export interface IndustryScreenerResp extends ScreenerResp {
  industry: string
}

export interface DimSignal {
  name: string
  desc: string
  points: number
}

export interface DimDetail {
  dim: string
  label: string
  weight: number
  score: number
  signals: DimSignal[]
}

export interface SignalResult {
  direction: 'buy' | 'sell' | 'hold'
  score: number
  raw_score: number
  confidence: string
  multiplier: number
  dims: DimDetail[]
  threshold: { buy: number; sell: number }
}

export interface PriceLevels {
  entry: number[]
  stop: number | null
  targets: number[]
  support: number | null
  resistance: number | null
  ratio: number | null
}

export interface SignalCard {
  ts_code: string
  symbol: string
  name: string
  trade_date: string
  trend: Trend
  signal: SignalResult
  levels: PriceLevels
  invalidate: string
  ts: string
}

export interface AlertRule {
  id: number
  ts_code: string
  symbol: string
  name: string
  cond_type: string
  params: Record<string, unknown>
  channels: string[]
  cooldown_minutes: number
  enabled: boolean
  created_at: string
  last_triggered_at: string
}

export interface AlertRecord {
  id: number
  rule_id: number
  ts_code: string
  content: string
  triggered_at: string
  status: string
}

export interface BacktestTrade {
  buy_date: string
  buy_price: number
  sell_date: string
  sell_price: number
  pnl_pct: number
  hold_days: number
  reason: string
}

export interface BacktestStats {
  total_return: number
  annualized: number
  trade_count: number
  win_rate: number
  avg_win: number
  avg_loss: number
  profit_factor: number
  max_drawdown: number
  sharpe: number
  days: number
  period: string
}

export interface BacktestResult {
  ts_code: string
  name: string
  conditions: string[]
  start: string
  end: string
  trades: BacktestTrade[]
  stats: BacktestStats
  equity_curve: [string, number][]
}

export interface ReportSignal {
  symbol: string
  name: string
  ts_code: string
  strategy: string
  close: number
  pct_chg: number
  direction: string
  score: number | null
  trend: string
  hits: string[]
  // 精选字段
  trend_label?: string
  reasons?: string[]
  refine_score?: number
  // 进化权重（强化1.3 / 稳定1.0 / 观察0.8 / 淘汰0.3）
  weight?: number
}

export interface ReportWatch {
  symbol: string
  name: string
  ts_code: string
  close: number
  pct_chg: number
  strategy: string
  hits: string[]
  reasons?: string[]
  refine_score?: number
  trend_label?: string
  source?: string
  source_label?: string
  // 进化权重（强化1.3 / 稳定1.0 / 观察0.8 / 淘汰0.3）
  weight?: number
}

export interface ReportStrategyStat {
  id: string
  name: string
  traded: boolean
  error?: string // F2 fix: 后端 report_service 在全部样本回测失败时下发 error（非"无交易"），前端据此分辨
  samples?: number
  avg_win_rate?: number
  avg_return?: number
  avg_profit_factor?: number
  avg_max_drawdown?: number
  total_trades?: number
  period_days?: number
}

export interface DailyReport {
  date: string
  generated_at: string
  is_ready?: boolean // false = 收盘前未生成复盘
  reason?: string
  available_time?: string
  market: Overview | null
  signals: ReportSignal[]
  watch: ReportWatch[]
  strategy_stats: ReportStrategyStat[]
  forecast?: OperationForecast | null
}

export interface EvolutionSkillItem {
  environment: string
  strategy_type: string
  skill_name: string
  description: string
  sample_count: number
  win_rate_3d: number | null
  hit_rate_3d: number | null
  avg_3d: number | null
  status: string // 强化/稳定/观察/淘汰
  weight: number
  last_updated: string
}

export interface EvolutionDashboard {
  skills: EvolutionSkillItem[]
  total_records: number
  filled_records: number
  recent_dates: string[]
  ts: string
}

// ---------------- 策略自我进化中枢（终极策略/权重/轮次） ----------------

export interface MasterStrategyItem {
  environment: string
  board: string
  strategy_type: string
  strategy_name: string
  sample_count: number
  win_rate_1d: number | null
  win_rate_3d: number | null
  hit_rate_3d: number | null
  avg_3d: number | null
  avg_5d: number | null
  status: string
  weight: number
  advice: string
  last_updated: string
}

export interface MasterSkillWeight {
  environment: string
  strategy_type: string
  strategy_name: string
  weight: number
  status: string
  sample_count: number
  win_rate_3d: number | null
  updated_round: number
  last_updated: string
}

export interface MasterRound {
  round_no: number
  trade_date: string
  environment: string
  total_records: number
  filled_records: number
  skill_stats: Record<string, number>
  strategy_summary: Record<string, { name: string; n: number; win_rate_3d: number; hit_rate_3d: number; avg_3d: number }>
  weight_changes: Record<string, { from: number; to: number; status: string }>
  note: string
  created_at: string
}

/** 进化中枢 · 胜率达标进度（3日胜率/达标率 vs 目标线） */
export interface MasterGoalProgress {
  samples: number
  win_rate_3d: number | null
  hit_rate_3d: number | null
  target_win: number
  target_hit: number
  gap_win: number | null
  gap_hit: number | null
  status: string // 达标 / 接近达标 / 待提升
  // F7 fix: 口径标识——同一数字在整体口径=达标率、三线 v2=胜率，语义相反，必须显式标注（D3）
  caliber?: string
  caliber_note?: string
}

export interface MasterDashboard {
  master_strategies: MasterStrategyItem[]
  skill_weights: MasterSkillWeight[]
  rounds: MasterRound[]
  goal_progress?: MasterGoalProgress | null
  ts: string
}

// ---------------- 进化理想 · 三线达标进度（短线/波段/长线，E3） ----------------

/** 单条达标线的目标口径（胜率分线取值 + 盈亏比 + E(R)，源自 evaluate_line） */
export interface LineTargets {
  line: string // short / mid / long
  win_rate_target: number // 分线胜率目标（%）：短线 50 / 波段 45 / 长线 40
  payoff_target: number // 盈亏比目标：1.5
  er_target: number // 期望收益 E(R) 目标：0
  win_rate_ok: boolean
  payoff_ok: boolean
  er_ok: boolean
  passed: number // 达标项数 0-3
  all_passed: boolean
}

/** 阶段有效性标注（2026-11-26 加；GET /evolution/stage-validity） */
export interface StageValidityItem {
  strategy: string
  label: string
  n: number
  win_rate: number | null
  avg_ret: number | null
  verdict: string
}

export interface StagePhaseStat {
  n_strategies: number
  avg_win_rate: number | null
  avg_ret: number | null
  warning: string | null
}

export interface StageValidityResp {
  current_phase: string | null
  phases: string[]
  verdict_rule: string
  min_samples: number
  lookback_days: number
  phase_stats: Record<string, StagePhaseStat>
  data: Record<string, StageValidityItem[]>
}

/** 三线达标进度（GET /evolution/line-progress 返回项） */
export interface LineProgress {
  line: string // short / mid / long
  label: string // ⚡ 短线客 / 📈 波段客 / 🏦 长线客
  n: number // 样本数（<20 → insufficient）
  insufficient: boolean
  win_rate: number | null // 胜率（%，0-100）
  payoff: number | null // 盈亏比
  avg_ret: number | null // E(R) 平均收益（%）
  passed: number
  all_passed: boolean
  targets: LineTargets
}

// ---------------- 进化理想 · 三线达标进度 v2（成本/环境/换手率三模块） ----------------

/** 三线达标进度 v2 单线（GET /evolution/line-progress-v2，v1 超集） */
export interface LineProgressV2 {
  line: string // short / mid / long
  label: string
  win_rate: number | null // 胜率（%，0-100）
  payoff: number | null // 盈亏比
  er_gross: number | null // 裸收益 E(R)（不含成本，%）
  er_net: number | null // 成本后 E(R)（%）
  cost_impact: number | null // er_gross - er_net（后端算好下发）
  turnover_annual: number | null // 年换手率（%）
  annual_cost: number | null // 年化成本（%）
  net_annual_return: number | null // 成本后年化（%）
  avg_ret: number | null // E(R) 平均收益（%，bullet meta 沿用 v1 口径）
  turnover_basis?: string | null // 换手口径说明（如「假设每日全换手 ×250 交易日」）
  insufficient: boolean // 样本 <20
  active_today: boolean | null // 该线在当前环境态是否可出手（E(R)>0；按线绑定，非全局开关）
  position_band: string | null // 该线自己的仓位带，如 "2~4"（不带「成」字，前端追加）
  targets: LineTargets // v1 裸收益口径（向后兼容，勿用做达标徽章）
  targets_net?: LineTargets // **成本后权威判定**（单 0235/0306：徽章只认这个；v1 回退时缺省）
  status?: string // pass / near / fail / insufficient / env-insufficient / env-alert
  status_net?: string // 成本后状态：pass / fail / insufficient（徽章取此值）
}

/** 环境总览卡（v2，首屏顶部） */
export interface EnvOverview {
  current_state: string // 冰点 / 复苏 / 高潮 / 退潮
  samples: number // 环境样本天数（<20 → 灰态「仅供参考」）
  days_total?: number // 环境序列总天数
  position_band: string // 仓位参考带区间，如 "0~2"（0-10 成，不带「成」字）
  is_active_today: boolean // 今日是否出手（env_alert 判定输入）
  alert: boolean // 退潮 + 出手 → 红色警示条（后端算好下发）
  alert_text?: string // 警示文案（由后端按当前态生成，**勿前端硬编码**）
  as_of?: string | null // 环境数据截止交易日
  matrix_source?: string // 矩阵数据来源自证
}

/** 环境 × 三线矩阵行（3×4 展开） */
export interface EnvMatrixRow {
  line: string // short / mid / long
  env_state: string // 冰点 / 复苏 / 高潮 / 退潮
  win_rate: number | null
  er: number | null
  samples: number // <20 → 数据不足灰态
  status?: string // env-insufficient 等
}

/** line-progress-v2 完整响应 */
/** 终极策略四层数据（混合动态策略 · 2026-09-22） */
export interface UltimateStrategy {
  /** 选股层三态（DSH 单 20260925-1840）：ok=有候选 · empty=已跑完且零候选 · failed=未跑/失败 */
  selection_state: {
    state: 'ok' | 'empty' | 'failed'
    /** failed 态的失败原因（人话，含采集刻口径） */
    reason: string
    /** 该状态对应的数据日期（= 选股层判定日期） */
    as_of: string | null
    /** 判定时刻（本地刻，秒级） */
    checked_at: string
    /** 机械复算证据：候选行数 / 进化轮次是否存在 / 轮次号 */
    evidence: {
      candidate_count: number | null
      round_exists: boolean | null
      round_no: number | null
    }
  }
  decision: {
    date: string
    env: string | null
    action: string
    position_level: string
    scale: number | null
    allow: boolean | null
    data_as_of?: string
    reason?: string
  }
  portfolio: {
    date: string
    total_picks: number
    strategy_count: number
    strategies: { strategy_type: string; count: number; avg_score: number | null }[]
  }
  execution: {
    date: string
    candidate_count: number
    top_n: number
    count: number
    picks: {
      ts_code: string
      symbol: string
      name: string
      strategy_type: string
      score: number | null
      entry_price: number | null
      stop_price: number | null
      risk_pct: number | null
      limit_ok: boolean | null
    }[]
  }
  validation: UltimateValidation | null
}

export interface UltimateValidation {
  as_of: string
  note: string
  configs: {
    name: string
    total: number | null
    annual: number | null
    mdd: number
    sharpe: number | null
    n_rebal: number
    n_gate: number
    curve: number[]
  }[]
}

export interface LineProgressV2Resp {
  lines: LineProgressV2[]
  env: EnvOverview | null
  env_matrix: EnvMatrixRow[] | null
}

// ---------------- 操作预判（复盘核心） ----------------

export interface OperationForecast {
  generated_at: string
  is_ready?: boolean
  reason?: string
  available_time?: string
  market_guide: {    env: string
    position_multiplier: number
    position_advice: string
    emotion_note: string
    stock_type_advice: { type: string; advice: string }[]
    summary: string
  }
  positions: OperationForecastPosition[]
  candidates: BuildCandidate[]
}

export interface OperationForecastPosition {
  symbol: string
  name: string
  source: string
  close: number | null
  buy_price: number | null
  float_pnl_pct: number | null
  stop: number | null
  entry: number[] | null
  operation: string
  operation_level: string // danger / warn / info / good
  horizon: HorizonInfo | null
  signals: string[]
  signal_score: number | null
  direction: string
  confidence: string
  trend_label: string
  trend_level: number
  advice: string
}

export interface BuildCandidate {
  source: string // 早盘宝 / 盘尾宝
  data_date: string // 选股数据日期（区分当天锁定 vs 最近历史）
  symbol: string
  name: string
  refine_score: number | null
  board: string // 新浪行业
  market: string // 主板/创业板/科创板/北交所
  operation: string
  operation_level: string
  build_position: boolean
  build_score: number | null // 建仓质量分（信号+共振+盈亏比+历史回测+维度共振）
  horizon: HorizonInfo | null // 适配交易周期（短线/波段中线/长线）
  backtest: {
    win_rate: number | null
    trade_count: number
    profit_factor: number | null
    max_drawdown: number | null
    annualized: number | null
    period: string
  } | null
  logic: string[]
  advice: string
  entry?: number[] | null
  stop?: number | null
}

export interface NewsItem {
  title: string
  summary: string
  source: string
  publish_time: string
  sentiment_label: string
  sentiment_score: number
}

export interface FinancialItem {
  report_date: string
  eps: number | null
  bps: number | null
  roe: number | null
  revenue_yoy: number | null
  profit_yoy: number | null
  gross_margin: number | null
  debt_ratio: number | null
}

export interface StockAnalysis {
  stock: StockInfo
  klines: Kline[]
  indicators: IndicatorRow[]
  trend: Trend
  fund: FundDeal[]
  margin: MarginRow[]
  news: NewsItem[]
  financial: FinancialItem[]
  valuation: Record<string, { trade_date: string; value: number }>
  profit_effect?: ProfitEffect | null
}

export interface ProfitEffect {
  score: number
  ret_5d: number
  ret_20d: number
  up_ratio: number
  is_20d_high: boolean
  is_60d_high: boolean
  label: string
  reasons: string[]
}

export interface WatchItem {
  id: number
  ts_code: string
  symbol: string
  group_name: string
  note: string
  close: number | null
  pct_chg: number | null
  trade_date: string | null
  name: string
}

// ---------------- 真实持仓（手动录入，主页持仓板块） ----------------

export interface RealPosition {
  id: number
  ts_code: string
  symbol: string
  name: string
  qty: number
  avg_cost: number
  cost_total: number
  close: number | null
  pct_chg: number | null
  mv: number | null
  float_pnl: number | null
  float_pnl_pct: number | null
  stop_price: number | null
  note: string
  updated_at: string
}

export interface RealTradeItem {
  id: number
  symbol: string
  name: string
  action: string // buy / sell
  price: number
  qty: number
  amount: number
  pnl: number | null
  pnl_pct: number | null
  trade_date: string
  reason: string
}

export interface SimPositionItem {
  id: number
  ts_code: string
  symbol: string
  name: string
  strategy: string
  buy_date: string
  buy_price: number
  qty: number
  status: string
  stop_price: number | null
  sell_date: string
  sell_price: number | null
  pnl_pct: number | null
  current: number | null
  float_pnl_pct: number | null
}

export interface SimSummary {
  position_count: number
  closed_count: number
  total_mv: number
  total_cost: number
  total_pnl: number
  total_pnl_pct: number
}

export interface SimData {
  positions: SimPositionItem[]
  summary: SimSummary
}

export interface SimTrade {
  id: number
  symbol: string
  name: string
  strategy: string
  action: string
  price: number
  qty: number
  trade_date: string
  reason: string
}

export interface MorningItem {
  symbol: string
  name: string
  price: number
  pct_chg: number
  score: number
  reasons: string[]
  suggestion: string
  detail: Record<string, number | null>
  why_pick?: string[]
}

export interface MorningOverall {
  samples: number
  win_1d?: number | null
  win_3d?: number | null
  win_5d?: number | null
  avg_1d?: number | null
  avg_3d?: number | null
  avg_5d?: number | null
}

export interface MorningFactorStat {
  name: string
  key: string
  samples: number
  win_1d?: number | null
  win_3d?: number | null
  win_5d?: number | null
  avg_3d?: number | null
  exclusive_samples?: number
  exclusive_win_3d?: number | null
  exclusive_win_5d?: number | null
  verdict?: string
}

export interface MorningSuggStat {
  suggestion: string
  samples: number
  win_1d?: number | null
  win_3d?: number | null
  win_5d?: number | null
}

export interface MorningStats {
  samples: number
  overall: MorningOverall | null
  by_factor: MorningFactorStat[]
  by_suggestion: MorningSuggStat[]
  monitor?: StrategyMonitor | null
}

export interface MorningDayItem {
  symbol: string
  name: string
  close?: number | null
  day_close?: number | null
  day_pct?: number | null
  suggestion: string
}

export interface MorningDayResult {
  date: string
  picked: number
  closed: number
  avg_pct?: number | null
  win_count: number
  win_rate?: number | null
  best?: number | null
  worst?: number | null
  items: MorningDayItem[]
}

export interface MorningResult {
  date: string
  generated_at: string
  is_trade_day?: boolean
  status?: string // pending = 未到生成时间；emotion_blocked = 情绪闸门拦截（D8①）
  available_time?: string
  emotion_phase?: string // 情绪闸门拦截时的情绪周期（冰点/退潮）
  emotion_score?: number | null
  limit_up_count?: number | null // 情绪明细透传（豆包建议4）：昨日涨停家数
  limit_down_count?: number | null // 昨日跌停家数
  prev_limit_up_avg_pct?: number | null // 昨日涨停今日平均涨跌幅
  reason?: string
  horizon?: HorizonInfo
  scanned: number
  qualified: number
  results: MorningItem[]
  suggestion_dist: Record<string, number>
  stats?: MorningStats | null
  emotion?: Emotion | null
  gate?: MoneyGate | null
}

export interface TailItem {
  symbol: string
  ts_code: string
  name: string
  snap_score?: number
  signal_score?: number
  composite_score?: number
  direction?: string
  confidence?: string
  trend_label?: string
  reasons?: string[]
  price?: number
  pct_chg?: number
  entry?: number[]
  stop?: number | null
  is_value_latent?: boolean
  upside_reasons?: string[]
}

export interface TailScoreBand {
  band: string
  samples: number
  win_1d?: number | null
  win_3d?: number | null
  win_5d?: number | null
}

export interface TailStats {
  samples: number
  win_1d?: number | null
  win_3d?: number | null
  win_5d?: number | null
  avg_1d?: number | null
  avg_3d?: number | null
  avg_5d?: number | null
  max_5d_avg?: number | null
  avg_win_3d?: number | null
  avg_loss_3d?: number | null
  by_score: TailScoreBand[]
  monitor?: StrategyMonitor | null
}

export interface StrategyMonitor {
  status: string
  recent_win?: number | null
  overall_win?: number | null
  recent_samples: number
  note: string
}

export interface PositionAdvice {
  position_pct: number
  suggestion: string
  method: string
  emotion_note: string
  max_loss_note: string
}

export interface MoneyGate {
  gate: string
  label: string
  allow: boolean
  advice: string
  emotion_phase?: string
  prev_limit_up_avg_pct?: number | null
  is_pending?: boolean
  is_reference?: boolean // 上一交易日参考模式（豆包方案A，2026-08-31）
  reference_note?: string
  data_date?: string
}

export interface TailResult {
  date: string
  generated_at: string
  is_trade_day?: boolean
  status?: string
  available_time?: string
  horizon?: HorizonInfo
  scanned: number
  candidates?: number
  threshold: number
  results: TailItem[]
  stats: TailStats | null
  emotion?: Emotion | null
  gate?: MoneyGate | null
  position?: PositionAdvice | null
}

export interface EtfPump {
  pump_level: string
  pump_score: number
  pump_reasons: string[]
}

export interface MicroDragonFin {
  report_date?: string
  roe?: number | null
  gross_margin?: number | null
  profit_yoy?: number | null
  revenue_yoy?: number | null
  debt_ratio?: number | null
}

export interface MicroDragonItem {
  symbol: string
  ts_code: string
  name: string
  industry: string
  total_mv: number
  score: number
  margin_trend: string
  reasons: string[]
  fin?: MicroDragonFin
  risk_points: string[]
  verify_list: string[]
}

export interface MicroDragonResult {
  date: string
  generated_at: string
  is_trade_day?: boolean
  status?: string
  available_time?: string
  horizon?: HorizonInfo
  scanned: number
  mv_funnel: number
  results: MicroDragonItem[]
  stats?: DragonStats | null
}

export interface DragonStats {
  samples: number
  overall: {
    samples: number
    win_1d?: number | null
    win_3d?: number | null
    win_5d?: number | null
    avg_3d?: number | null
    avg_5d?: number | null
  } | null
  by_trend: {
    trend: string
    samples: number
    win_1d?: number | null
    win_3d?: number | null
    win_5d?: number | null
    avg_5d?: number | null
  }[]
}

// ============ A杀反抽战法（观察池模式，独立进化） ============
export interface ReboundItem {
  symbol: string
  ts_code: string
  name: string
  status?: string
  added_date?: string
  is_new?: boolean
  close?: number
  score?: number
  peak_high?: number
  cum10_max?: number
  amount_ratio?: number
  drawdown?: number
  max_drawdown?: number
  drop_days?: number
  crash_count?: number
  rsi?: number
  volume_ratio?: number
  pattern?: string
  max_limit_days?: number
  target_price?: number
  stop_price?: number
  trigger_count?: number
  reasons?: string[] | Record<string, unknown>
  trigger_date?: string
  pct_1d?: number | null
  pct_3d?: number | null
  pct_5d?: number | null
}

export interface ReboundSkill {
  band: string
  rsi_bucket: string
  vr_bucket: string
  skill_name: string
  description?: string
  sample_count: number
  win_3d?: number | null
  win_5d?: number | null
  avg_5d?: number | null
  status: string
  weight: number
  last_updated?: string
}

export interface ReboundStats {
  samples: number
  overall: {
    samples: number
    win_1d?: number | null
    win_3d?: number | null
    win_5d?: number | null
    avg_3d?: number | null
    avg_5d?: number | null
  } | null
  by_band: {
    band: string
    samples: number
    win_1d?: number | null
    win_3d?: number | null
    win_5d?: number | null
    avg_5d?: number | null
  }[]
}

export interface ReboundResult {
  date: string
  generated_at: string
  is_trade_day?: boolean
  status?: string
  available_time?: string
  horizon?: HorizonInfo
  scanned: number
  watch_pool: ReboundItem[]
  today_triggers: ReboundItem[]
  new_added: ReboundItem[]
  skills?: ReboundSkill[] | null
  stats?: ReboundStats | null
}

export interface EtfItem {
  symbol: string
  name: string
  price?: number
  nav?: number
  pct_chg?: number
  amount?: number
  total_mv?: number
  premium_rate?: number
  turnover_rate?: number
  ret_1m?: number
  ret_3m?: number
  ret_6m?: number
  ret_1y?: number
  fee_rate?: number
  track_index?: string
  score: number
  reasons: string[]
  type: string
  category?: string
  pump?: EtfPump
}

export interface EtfResult {
  on_market?: EtfItem[]
  off_market?: EtfItem[]
}

export interface EtfQualityBlock {
  on_market?: EtfItem[]
  off_market?: EtfItem[]
}

export interface EtfQualityResult {
  broad?: EtfQualityBlock
  industry?: EtfQualityBlock
  strategy?: EtfQualityBlock
  cross?: EtfQualityBlock
  commodity?: EtfQualityBlock
}

export interface EtfCategory {
  key: string
  label: string
  desc: string
}

interface ApiResp<T> {
  code: number
  msg: string
  data: T | null
}

// 影子策略（CH-3 中证1000 指增）：净值逐日序列
interface ShadowNavItem {
  trade_date: string
  strategy_ret: number
  benchmark_ret: number
  excess_ret: number
  strategy_nav: number
  benchmark_nav: number
  excess_nav: number
}
interface ShadowHoldings {
  trade_date: string | null
  count: number
  weight_sum: number
  top: { ts_code: string; weight: number }[]
}

// 当天决策台（第四步前端重构）：预告方向 + 当天选股 + 新闻发酵
interface ForecastDetail {
  ts_code: string
  end_date: string
  ann_date: string
  type: string
  p_change_min: number | null
  p_change_max: number | null
  net_profit_min: number | null
  net_profit_max: number | null
}
interface ForecastDirection {
  days: number
  count: number
  distribution: Record<string, number>
  detail: ForecastDetail[]
}
interface DashboardToday {
  forecast_distribution: Record<string, number>
  picks: {
    morning: { trade_date: string | null; count: number }
    tail: { trade_date: string | null; count: number }
    shadow: { trade_date: string | null; count: number }
  }
  news: { title: string; publish_time: string }[]
}
interface ModelJudgmentItem {
  judge_date: string
  model: string
  target: string
  logic: string
  risk: string
  strategy_advice: string
}
interface WinningPickItem {
  pick_date: string
  ts_code: string
  name: string
  rank: number
  combo_score: number | null
  gross_margin_qoq: number | null
  contract_liab_yoy: number | null
  regime: string
  stop_pct: number | null
  position_cap: number | null
}
interface ShadowObservation {
  samples: number
  win_rate: number | null
  lift: number | null
  mean_ret: number | null
  horizon: number
  detail: { pick_date: string; ts_code: string; name: string; ret: number }[]
}

// 访问口令：从 localStorage 读；改用 Authorization 头传输（避免 token 明文进 URL，防局域网嗅探/access log 泄露）
function authHeader(): Record<string, string> {
  try {
    const t = localStorage.getItem('stockpulse_token')
    return t ? { Authorization: `Bearer ${t}` } : {}
  } catch {
    return {}
  }
}

// 把技术性错误转换成用户可理解的友好提示
function friendlyMsg(msg: string): string {
  const m = msg || ''
  if (/RemoteDisconnected|Connection aborted|ECONNREFUSED|连接失败|Connection reset|timeout|超时/i.test(m)) {
    return '数据源暂时不可用（网络连接失败），请稍后重试'
  }
  if (/401|未授权/.test(m)) {
    return '访问口令错误或已过期，请重新输入'
  }
  if (/404|未知指数|无数据/.test(m)) {
    return '未找到相关数据，可能代码有误或数据尚未采集'
  }
  if (/报告生成失败/.test(m)) {
    return '报告生成超时，请稍后重试（首次生成约需 1 分钟）'
  }
  if (/数据获取失败|获取失败/.test(m)) {
    return '数据获取失败，请稍后重试'
  }
  return m
}

async function get<T>(path: string): Promise<T> {
  const resp = await fetch(path, { headers: authHeader() })
  const body = (await resp.json()) as ApiResp<T>
  if (body.code !== 0 || body.data === null) {
    throw new Error(friendlyMsg(body.msg || `请求失败: ${path}`))
  }
  return body.data
}

export const api = {
  overview: () => get<Overview>('/api/v1/market/overview'),
  external: () => get<External>('/api/v1/market/external'),
  search: (q: string) => get<SearchResult[]>(`/api/v1/stock/search?q=${encodeURIComponent(q)}`),
  analysis: (code: string) => get<StockAnalysis>(`/api/v1/stock/${code}/analysis`),
  strategies: () => get<Strategy[]>('/api/v1/screener/strategies'),
  runScreener: (body: { strategy_id?: string; conditions?: string[]; limit?: number }) =>
    post<ScreenerResp>('/api/v1/screener/run', body),
  screenerIndustries: () => get<IndustryInfo[]>('/api/v1/screener/industries'),
  screenerIndustry: (industry: string, limit = 10) =>
    get<IndustryScreenerResp>(`/api/v1/screener/industry?industry=${encodeURIComponent(industry)}&limit=${limit}`),
  signal: (code: string) => get<SignalCard>(`/api/v1/signal/${code}`),
  alertRules: () => get<AlertRule[]>('/api/v1/alerts/rules'),
  createAlertRule: (body: unknown) => post<{ id: number }>('/api/v1/alerts/rules', body),
  updateAlertRule: (id: number, body: unknown) => put<AlertRule>(`/api/v1/alerts/rules/${id}`, body),
  deleteAlertRule: (id: number) => del(`/api/v1/alerts/rules/${id}`),
  alertRecords: (limit = 50) => get<AlertRecord[]>(`/api/v1/alerts/records?limit=${limit}`),
  scanAlerts: () => post<{ checked: number; triggered: number }>('/api/v1/alerts/scan', {}),
  runBacktest: (body: {
    code: string
    conditions: string[]
    start_date?: string
    end_date?: string
    stop_loss?: number
    max_hold_days?: number
  }) => post<BacktestResult>('/api/v1/backtest/run', body),
  dailyReport: (date = '') => get<DailyReport>(`/api/v1/reports/daily${date ? `?date=${date}` : ''}`),
  operationForecast: () => get<OperationForecast>('/api/v1/reports/forecast'),
  // 策略自我进化
  evolutionDashboard: () => get<EvolutionDashboard>('/api/v1/evolution/dashboard'),
  evolutionMaster: () => get<MasterDashboard>('/api/v1/evolution/master'),
  // 影子策略（CH-3 中证1000 指增 · 独立于进化链）
  shadowNav: () => get<ShadowNavItem[]>('/api/v1/shadow/nav'),
  shadowHoldings: () => get<ShadowHoldings>('/api/v1/shadow/holdings'),
  // 当天决策台（第四步：可视化看盘 + 当天选股/预告方向/新闻发酵）
  forecastDirection: (days = 7) => get<ForecastDirection>(`/api/v1/dashboard/forecast-direction?days=${days}`),
  dashboardToday: (days = 7) => get<DashboardToday>(`/api/v1/dashboard/today?days=${days}`),
  modelJudgment: (judge_date = '') => get<ModelJudgmentItem[]>(`/api/v1/dashboard/model-judgment${judge_date ? `?judge_date=${judge_date}` : ''}`),
  winningPick: (pick_date = '') => get<WinningPickItem[]>(`/api/v1/dashboard/winning-pick${pick_date ? `?pick_date=${pick_date}` : ''}`),
  shadowObservation: () => get<ShadowObservation>('/api/v1/dashboard/shadow-observation'),
  // 进化理想 · 三线达标进度（短线/波段/长线）
  lineProgress: () => get<LineProgress[]>('/api/v1/evolution/line-progress'),
  // 三线达标进度 v2（成本落差条 / 环境总览卡 / 环境×三线矩阵 / 换手率自证）
  lineProgressV2: () => get<LineProgressV2Resp>('/api/v1/evolution/line-progress-v2'),
    stageValidity: (phase?: string) =>
      get<StageValidityResp>(`/api/v1/evolution/stage-validity${phase ? `?phase=${encodeURIComponent(phase)}` : ''}`),
  // 终极策略四层数据（混合动态策略：①决策 ②组合 ③执行 ④验证）
  ultimateStrategy: (date = '') =>
    get<UltimateStrategy>(`/api/v1/evolution/ultimate-strategy${date ? `?date=${date}` : ''}`),
  ultimateValidation: () => get<UltimateValidation>('/api/v1/evolution/ultimate-validation'),
  watchlist: () => get<WatchItem[]>('/api/v1/watchlist'),
  addWatch: (ts_code: string, group_name = '默认') => post<{ id: number }>('/api/v1/watchlist', { ts_code, group_name }),
  removeWatch: (id: number) => del(`/api/v1/watchlist/${id}`),
  // 真实持仓（手动录入，主页持仓板块）
  realPositions: () => get<RealPosition[]>('/api/v1/real-position/positions'),
  realTrades: (limit = 50) => get<RealTradeItem[]>(`/api/v1/real-position/trades?limit=${limit}`),
  realBuy: (body: { ts_code: string; price: number; qty: number; trade_date?: string; stop_price?: number | null; note?: string }) =>
    post<{ id: number; symbol: string; name: string; qty: number; avg_cost: number }>('/api/v1/real-position/buy', body),
  realSell: (body: { ts_code: string; price: number; qty: number; trade_date?: string; reason?: string }) =>
    post<{ closed: boolean; symbol: string; name: string; pnl: number; pnl_pct: number; remain_qty: number }>('/api/v1/real-position/sell', body),
  realSetStop: (id: number, stop_price: number | null) => post<{ id: number; stop_price: number | null }>(`/api/v1/real-position/${id}/stop`, { stop_price }),
  realDelete: (id: number) => del(`/api/v1/real-position/${id}`),
  simPositions: () => get<SimData>('/api/v1/sim/positions'),
  simOpen: (code: string, strategy = 'manual') => post<{ id: number; price: number }>('/api/v1/sim/open', { code, strategy, stop_loss: 0.08 }),
  simClose: (id: number) => post<{ id: number; price: number; pnl_pct: number }>(`/api/v1/sim/close/${id}`, { reason: '手动平仓' }),
  simCheckStop: () => post<{ checked: number; closed: number }>('/api/v1/sim/check-stop', {}),
  simTrades: (limit = 30) => get<SimTrade[]>(`/api/v1/sim/trades?limit=${limit}`),
  morningScreen: (limit = 10, date = '') => get<MorningResult>(`/api/v1/morning/screen?limit=${limit}${date ? `&date=${date}` : ''}`),
  morningDay: () => get<MorningDayResult>(`/api/v1/morning/day`),
  morningStats: (days = 60) => get<MorningStats>(`/api/v1/morning/stats?days=${days}`),
  etfScreen: (kind = 'all', limit = 10, category = '') =>
    get<EtfResult>(`/api/v1/etf/screen?kind=${kind}&limit=${limit}&category=${category}`),
  etfCategories: () => get<EtfCategory[]>('/api/v1/etf/categories'),
  etfSearch: (q: string, limit = 20) => get<EtfResult>(`/api/v1/etf/search?q=${encodeURIComponent(q)}&limit=${limit}`),
  etfQuality: (perCategory = 3) => get<EtfQualityResult>(`/api/v1/etf/quality?per_category=${perCategory}`),
  indexKline: (code: string, days = 250, period = 'daily') =>
    get<IndexKlineResult>(`/api/v1/index/${code}/kline?days=${days}&period=${period}`),
  fundOverview: () => get<FundOverview>(`/api/v1/market/fund-overview`),
  tailScreen: (limit = 10, threshold = 70, date = '') =>
    get<TailResult>(`/api/v1/tail/screen?limit=${limit}&threshold=${threshold}${date ? `&date=${date}` : ''}`),
  tailStats: (days = 30) => get<TailStats>(`/api/v1/tail/stats?days=${days}`),
  // bg=true：大盘页轻量预览 —— 只读当日锁定结果，未锁定时后端只触发一次后台生成并返回「未就绪」
  microDragon: (limit = 10, bg = false) => get<MicroDragonResult>(`/api/v1/microdragon/screen?limit=${limit}${bg ? '&bg=true' : ''}`),
  reboundScreen: (limit = 10, bg = false) => get<ReboundResult>(`/api/v1/rebound/screen?limit=${limit}${bg ? '&bg=true' : ''}`),
  emotion: () => get<Emotion>(`/api/v1/emotion/today`),
  marketNews: () => get<MarketNews>(`/api/v1/market/news`),
  dailyBrief: () => get<DailyBrief>('/api/v1/market/daily-brief'),
  realtimeQuotes: (symbols = '') => get<RealtimeQuotesData>(`/api/v1/market/realtime-quotes${symbols ? `?symbols=${encodeURIComponent(symbols)}` : ''}`),
  riskDashboard: () => get<RiskDashboard>('/api/v1/risk/dashboard'),
  riskCapital: () => get<CapitalEntry[]>('/api/v1/risk/capital'),
  riskAddCapital: (body: { entry_date: string; entry_type: string; amount: number; note?: string }) =>
    post<{ id: number }>('/api/v1/risk/capital', body),
  riskSnapshot: (intraday = false) => post<{ trade_date: string; equity: number; daily_pnl_pct: number; drawdown_pct: number; warnings: string[] }>(`/api/v1/risk/snapshot?intraday=${intraday}`, {}),
  riskIntradayStatus: () => get<IntradayStatus>('/api/v1/risk/intraday-status'),
  riskPositionSignals: () => get<PositionSignalData>('/api/v1/risk/position-signals'),
  riskDrawdown: (limit = 30) => get<DrawdownData>(`/api/v1/risk/drawdown?limit=${limit}`),
  riskPlans: (status = '') => get<TradePlan[]>(`/api/v1/risk/plans${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  riskCreatePlan: (body: {
    code: string
    plan_date: string
    buy_logic?: string
    entry_price?: number | null
    stop_price?: number | null
    target_price?: number | null
    position_pct?: number | null
  }) => post<TradePlan>('/api/v1/risk/plans', body),
  riskUpdatePlan: (id: number, body: Record<string, unknown>) => put<TradePlan>(`/api/v1/risk/plans/${id}`, body),
  riskDeletePlan: (id: number) => del(`/api/v1/risk/plans/${id}`),
  riskExecPlan: (id: number, exec_date: string, exec_price: number) =>
    post<TradePlan>(`/api/v1/risk/plans/${id}/exec`, { exec_date, exec_price }),
  riskClosePlan: (id: number, exit_date: string, exit_price: number, exit_reason: string) =>
    post<TradePlan>(`/api/v1/risk/plans/${id}/close`, { exit_date, exit_price, exit_reason }),
  riskAbandonPlan: (id: number, reason: string) => post<TradePlan>(`/api/v1/risk/plans/${id}/abandon`, { reason }),
  riskPlanReview: (id: number) => get<TradePlan>(`/api/v1/risk/plans/${id}/review`),
  riskConcentration: () => get<ConcentrationData>('/api/v1/risk/concentration'),
  marketLhb: (days = 5) => get<LhbData>(`/api/v1/market-struct/lhb?days=${days}`),
  marketLhbStats: (days = 60) => get<LhbStatsData>(`/api/v1/market-struct/lhb-stats?days=${days}`),
  marketConcepts: () => get<ConceptsData>('/api/v1/market-struct/concepts'),
  marketNorth: (days = 60) => get<NorthData>(`/api/v1/market-struct/north?days=${days}`),
  marketLadder: () => get<LadderData>('/api/v1/market-struct/ladder'),
  marketZtPools: (date = '') => get<ZtPoolsData>(`/api/v1/market-struct/zt-pools${date ? `?date=${date}` : ''}`),
  marketThsHot: () => get<ThsHotData>('/api/v1/market-struct/ths-hot'),
  trapFinance: (limit = 30) => get<TrapFinanceData>(`/api/v1/trap/finance?limit=${limit}`),
  trapUnlock: (days = 30) => get<TrapUnlockData>(`/api/v1/trap/unlock?days=${days}`),
  trapPledge: () => get<TrapPledgeData>('/api/v1/trap/pledge'),
  knowledge: (category = '') => get<KnowledgeData>(`/api/v1/knowledge${category ? `?category=${encodeURIComponent(category)}` : ''}`),
  journalList: (limit = 100, action = '', days = 90) => get<JournalData>(`/api/v1/journal?limit=${limit}${action ? `&action=${action}` : ''}&days=${days}`),
  journalLossAttr: (days = 180) => get<LossAttribution>(`/api/v1/journal/loss-attribution?days=${days}`),
  journalCreate: (body: Record<string, unknown>) => post<{ id: number }>('/api/v1/journal', body),
  journalUpdate: (id: number, body: Record<string, unknown>) => put<{ id: number }>(`/api/v1/journal/${id}`, body),
  journalDelete: (id: number) => del(`/api/v1/journal/${id}`),
  stockCard: (symbol: string) => get<StockCardData>(`/api/v1/stock-card/${encodeURIComponent(symbol)}`),
}

// ---------------- P1 市场结构类型 ----------------

export interface LhbStockRow {
  symbol: string
  name: string
  trade_date: string
  close: number | null
  pct_chg: number | null
  lhb_net: number
  lhb_buy: number
  lhb_sell: number
  market_amount: number | null
  net_ratio: number | null
  amount_ratio: number | null
  turnover_rate: number | null
  float_mv: number | null
  interpret: string
  reasons: string[]
}

export interface LhbInstitutionRow {
  symbol: string
  name: string
  trade_date: string
  reason: string
  close: number | null
  pct_chg: number | null
  jg_buy_count: number | null
  jg_sell_count: number | null
  jg_net: number | null
}

export interface LhbSeatRow {
  seat_name: string
  seat_code: string
  trade_date: string
  buy_count: number | null
  sell_count: number | null
  buy_amount: number | null
  sell_amount: number | null
  net_amount: number | null
  stocks: string
  youzi: string[]
  youzi_style: string[]
  youzi_premium: (string | null)[]
}

export interface LhbData {
  days: number
  trade_dates: string[]
  stocks: LhbStockRow[]
  institutions: LhbInstitutionRow[]
  seats: LhbSeatRow[]
  seat_disclaimer?: string
}

export interface LhbStatBucket {
  samples: number
  win_1d: number
  avg_1d: number
  // F3 fix: 5日字段可空——后端无 ret_5d 数据时当前返回 0.0 且无 n_5d，
  // 前端无路分辨"未回填 vs 真0"；类型先诚实可空化，后端改为 null 后前端即显示 --。
  // 注：当下后端仍下发 0.0，前端启发式猜"0=未回填"会造成反向误报（真0被隐藏），故不做启发式。
  win_5d: number | null
  avg_5d: number | null
  // F8 fix: 5日口径真实分母（与 samples 是两数；空桶时 n_5d=0 且 win_5d=None）（N1）
  n_5d?: number
}

export interface LhbStatsData {
  days: number
  stats: {
    overall: LhbStatBucket | null
    net_buy: LhbStatBucket | null
    net_sell: LhbStatBucket | null
    institution: LhbStatBucket | null
  }
}

export interface ConceptHeatRow {
  concept_code: string
  concept_name: string
  trade_date: string
  close: number
  pct_chg: number
  pct_5d: number | null
  pct_20d: number | null
}

export interface ConceptEventRow {
  event_date: string
  concept_name: string
  event: string
  leader: string
  member_count: number | null
}

export interface ConceptsData {
  concept_count: number
  heat_top: ConceptHeatRow[]
  heat_bottom: ConceptHeatRow[]
  events: ConceptEventRow[]
}

export interface NorthFlowRow {
  trade_date: string
  net_buy: number | null
  buy_amount: number | null
  sell_amount: number | null
  cum_net: number | null
  hold_mv: number | null
  leader_name: string
  leader_pct: number | null
  idx_name: string
  idx_pct: number | null
}

export interface NorthData {
  series: NorthFlowRow[]
  stats: {
    latest: NorthFlowRow | null
    sum_5d: number | null
    sum_20d: number | null
    cum_net: number | null
    hold_mv: number | null
  }
  note: string
}

export interface LadderStock {
  symbol: string
  name: string
  board: string
  board_type?: string
  reason?: string
  break_times?: number | null
  seal_rate?: number | null
  first_seal?: string
}

export interface LadderTier {
  height: number
  count: number
  stocks: LadderStock[]
}

export interface LadderData {
  error?: string
  trade_date?: string
  source?: string
  tiers?: LadderTier[]
  stats?: {
    limit_up_count: number
    true_limit_up: number
    max_height: number
    first_board_count: number
    zb_count?: number
    break_rate?: number
    dt_count?: number
    promote_rate?: number | null
    tier_promotion?: Record<string, { promoted: number; base: number; rate: number }>
  }
}

export interface ZtPoolItem {
  symbol: string
  name: string
  pct: number | null
  limit_days: number
  first_seal?: string
  seal_fund?: number | null
  break_times?: number | null
  industry?: string
  turnover?: number | null
  reason?: string
  board_type?: string
  seal_rate?: number | null
  high_days?: string
}

export interface ZbPoolItem {
  symbol: string
  name: string
  pct: number | null
  break_times?: number | null
  amplitude?: number | null
  industry?: string
}

export interface DtPoolItem {
  symbol: string
  name: string
  pct: number | null
  dt_days?: number | null
  open_times?: number | null
  industry?: string
}

export interface ZtPoolsData {
  error?: string
  trade_date?: string
  zt?: ZtPoolItem[]
  zb?: ZbPoolItem[]
  dt?: DtPoolItem[]
  sentiment?: { zt_count: number; zb_count: number; dt_count: number; break_rate: number; max_height: number; ladder: Record<string, number>; promote_rate: number | null }
}

export interface ThsHotItem {
  symbol: string
  name: string
  pct: number | null
  reason: string
  turnover: number | null
  amount: number | null
  dde_net: number | null
  market: string
}

export interface ThsHotData {
  trade_date?: string
  items: ThsHotItem[]
}

export interface TrapFinanceSignal {
  id: string
  name: string
  evidence: string
}

export interface TrapFinanceItem {
  symbol: string
  name: string
  risk_score: number
  risk_level: string
  signals: TrapFinanceSignal[]
  latest_report: string
}

export interface TrapFinanceData {
  total_scanned: number
  risky: TrapFinanceItem[]
  signal_stats: Record<string, number>
}

export interface TrapUnlockItem {
  symbol: string
  name: string
  free_date: string
  free_type: string
  shares: number | null
  able_shares: number | null
  ratio: number | null
  risk?: string
}

export interface TrapUnlockData {
  total: number
  high_count: number
  mid_count: number
  top: TrapUnlockItem[]
}

export interface TrapPledgeItem {
  symbol: string
  name: string
  industry: string
  // F9 fix: 每行自带快照 trade_date（后端 _ratio_dict 已下发）（A5）
  trade_date?: string | null
  pledge_ratio: number | null
  pledge_mv: number | null
  pledge_count: number | null
  pct_1y: number | null
  risk?: string
}

export interface TrapPledgeData {
  total: number
  high_count: number
  mid_count: number
  top: TrapPledgeItem[]
  profile: { series: { trade_date: string; total_ratio: number | null; company_count: number | null }[]; latest: Record<string, unknown> | null }
  // F9 fix: 上游数据时点与陈旧标记（staleness 纯函数下发）（A5）
  as_of?: string | null
  stale_days?: number | null
  stale?: boolean
}

// ---------------- P3 战法知识库 ----------------

export interface KnowledgeItem {
  id: number
  key: string
  name: string
  category: string
  env: string
  trigger: string
  entry: string
  stop: string
  exit: string
  risk: string
  source: string
}

export interface KnowledgeData {
  items: KnowledgeItem[]
  categories: string[]
}

// ---------------- P3 交易日记 / 个股速查卡 ----------------

export interface JournalItem {
  id: number
  trade_date: string
  symbol: string
  name: string
  action: string
  price: number | null
  qty: number | null
  pnl_pct: number | null
  logic: string
  review: string
  lesson: string
  mood: number | null
  created_at: string
}

export interface JournalStats {
  total: number
  win_count: number
  loss_count: number
  win_rate: number
  avg_pnl: number
  total_pnl: number
  best: number
  worst: number
  max_loss_streak: number
  current_streak: number
}

export interface JournalData {
  items: JournalItem[]
  stats: JournalStats
}

export interface LossAttribution {
  total: number
  loss_count: number
  loss_pct: number
  total_loss: number
  avg_loss: number
  by_action: Record<string, { count: number; avg: number }>
  by_mood: Record<string, { count: number; avg: number }>
  loss_size: { small: number; mid: number; big: number }
  top_lessons: string[]
}

export interface StockCardData {
  error?: string
  basic?: { symbol: string; name: string; industry: string; market: string; list_date: string; total_share: number | null; float_share: number | null }
  board?: string | null
  quote?: { trade_date: string; close: number | null; pct_chg: number | null }
  finance?: { report_date: string; roe: number | null; revenue_yoy: number | null; profit_yoy: number | null; gross_margin: number | null; debt_ratio: number | null }
  risk?: { risk_score: number; risk_level: string; signals: { id: string; name: string; evidence: string }[]; latest_report: string }
  valuation?: { pe_ttm: number | null; pb: number | null; trade_date: string }
  unlock?: { free_date: string; ratio: number | null; risk: string }[]
  pledge?: { pledge_ratio: number | null; pledge_mv: number | null; pledge_count: number | null; risk?: string }
  lhb?: { times: number; net: number } | null
  ths_reason?: string | null
}

// ---------------- P0 风控类型 ----------------

export interface CapitalEntry {
  id: number
  entry_date: string
  entry_type: string
  amount: number
  note: string
}

export interface RiskGoal {
  target: number
  progress: number
  gap: number
  reached: boolean
}

export interface IntradayStatus {
  trade_date: string
  base_equity: number | null
  current_equity: number | null
  day_pct: number
  frozen: boolean
  threshold: number
}

export interface PositionSignal {
  symbol: string
  name: string
  signal_type: string
  label: string
  detail: string
  level: string
}

export interface PositionSignalData {
  signals: PositionSignal[]
  checked: number
  emotion_phase: string
}

export interface RiskDashboard {
  year: number
  base_capital: number
  flows_ytd: number
  realized_ytd: number
  float_pnl: number
  capital: number
  equity: number
  ytd_pct: number
  goals: RiskGoal[]
  path?: {
    days_elapsed: number
    days_total: number
    days_remaining: number
    progress_time_pct: number
    targets: { target: number; required_monthly: number; gap: number }[]
  }
  monthly: { period: string; pnl: number }[]
  weekly: { period: string; pnl: number }[]
  open_count: number
  days_elapsed: number
  days_total: number
}

export interface EquitySnapRow {
  trade_date: string
  equity: number
  daily_pnl_pct: number
  peak_equity: number
  drawdown_pct: number
}

export interface RiskAlertRow {
  id: number
  content: string
  triggered_at: string
}

export interface DrawdownData {
  latest: EquitySnapRow | null
  series: EquitySnapRow[]
  status: { daily_warn: boolean; drawdown_warn: boolean }
  thresholds: { daily_loss: number; drawdown: number }
  alerts: RiskAlertRow[]
}

export interface PlanVerdict {
  exec_ok: boolean | null
  stop_hit: boolean
  target_hit: boolean
  pnl_pct: number | null
  discipline: string
}

export interface PlanOdds {
  risk_reward: number | null
  expectancy: number | null
  win_rate: number
  verdict: string
}

export interface TradePlan {
  id: number
  ts_code: string
  symbol: string
  name: string
  plan_date: string
  buy_logic: string
  entry_price: number | null
  stop_price: number | null
  target_price: number | null
  position_pct: number | null
  status: string
  exec_date: string
  exec_price: number | null
  exit_date: string
  exit_price: number | null
  exit_reason: string
  result_pnl_pct: number | null
  review: string
  created_at: string
  verdict?: PlanVerdict
  odds?: PlanOdds
}

export interface RiskPosition {
  id: number
  ts_code: string
  symbol: string
  name: string
  qty: number
  buy_price: number
  current: number | null
  mv: number
  float_pnl: number
  float_pnl_pct: number
  industry: string
}

export interface WeightWarn {
  symbol?: string
  name?: string
  industry?: string
  weight: number
}

export interface ConcentrationData {
  total_mv: number
  positions: RiskPosition[]
  stock_warnings: WeightWarn[]
  industry_warnings: WeightWarn[]
  max_stock: WeightWarn | null
  max_industry: WeightWarn | null
}

export interface IndexKlineResult {
  info: { code: string; name: string; period?: string }
  klines: Kline[]
  indicators: IndicatorRow[]
  ts: string
}

export interface FundStock {
  symbol: string
  name: string
  net: number
  pct_chg?: number
}

export interface FundIndustry {
  industry: string
  net: number
  pct?: number
}

export interface MarketNewsItem {
  symbol: string
  name: string
  title: string
  sentiment_score: number
  publish_time: string
}

/** 财经快讯条目（30 分钟实时刷新，板块标注） */
export interface FlashNewsItem {
  title: string
  sector: string // 标注板块（顿号分隔）
  direction: string // 利好/利空
  score: number | null
  important: boolean
  publish_time: string
  url: string
}

export interface MarketNews {
  bullish: FlashNewsItem[]
  bearish: FlashNewsItem[]
  ts: string
}

export interface DailyBrief {
  trade_date: string
  data_date?: string // 数据日期（最近交易日；非交易日沿用）
  is_trade_day?: boolean // 今天是否交易日
  market_phase?: 'pre_open' | 'trading' | 'after_close' | 'closed' // 时段（9-07 修：盘前标注随开盘切换）
  environment: { env: string; close: number; ma20: number; reason: string; position_multiplier: number } | null
  emotion: { trade_date: string; score: number; phase: string; prev_limit_up_avg_pct: number | null } | null
  money_effect: { trend_3d: number | null; trend_5d: number | null; improving: boolean | null; label: string } | null
  temperature: { score: number | null; level: string | null; up: number | null; down: number | null } | null
  position: { position_pct: number; suggestion: string } | null
  directions: string[]
  risks: string[]
  conclusion: string
}

export interface RealtimeQuote {
  symbol: string
  key: string
  name: string
  close: number | null
  pre_close: number | null
  time: string
  change: number | null
  pct_chg: number | null
}

export interface RealtimeQuotesData {
  quotes: RealtimeQuote[]
  ts: string
}

export interface FundOverview {
  total_main_inflow: number
  inflow_count: number
  outflow_count: number
  top_inflow: FundStock[]
  top_outflow: FundStock[]
  industry_top_in: FundIndustry[]
  industry_top_out: FundIndustry[]
  ts: string
}

export interface Emotion {
  trade_date: string
  limit_up_count: number
  limit_down_count: number
  true_limit_up: number
  max_height: number
  prev_limit_up_count: number
  prev_limit_up_avg_pct?: number | null
  prev_limit_up_win_rate?: number | null
  promotion_rate?: number | null
  emotion_score: number
  emotion_phase: string
  label: string
  activity?: number | null
  up_count: number
  down_count: number
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const resp = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeader() },
    body: JSON.stringify(body),
  })
  const result = (await resp.json()) as ApiResp<T>
  if (result.code !== 0 || result.data === null) {
    throw new Error(friendlyMsg(result.msg || `请求失败: ${path}`))
  }
  return result.data
}

async function put<T>(path: string, body: unknown): Promise<T> {
  const resp = await fetch(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeader() },
    body: JSON.stringify(body),
  })
  const result = (await resp.json()) as ApiResp<T>
  if (result.code !== 0 || result.data === null) {
    throw new Error(friendlyMsg(result.msg || `请求失败: ${path}`))
  }
  return result.data
}

async function del(path: string): Promise<void> {
  const resp = await fetch(path, { method: 'DELETE', headers: authHeader() })
  const result = (await resp.json()) as ApiResp<null>
  if (result.code !== 0) {
    throw new Error(friendlyMsg(result.msg || `请求失败: ${path}`))
  }
}

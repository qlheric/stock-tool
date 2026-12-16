# ORM 模型注册：import 进来即可被 Base.metadata 发现（create_all 建表）
from app.models.stock import StockBasic
from app.models.kline import KlineDaily, KlineMinute
from app.models.fundflow import BigDeal, IndustryFlow
from app.models.north_margin import NorthHold, NorthSummary, MarginDetail
from app.models.futures_market import FuturesDaily, MarketDaily
from app.models.indicator import IndicatorDaily
from app.models.alert import AlertRule, AlertRecord
from app.models.enhance import StockNews, FinancialMetric, ValuationDaily
from app.models.winning_pick import WinningPick
from app.models.watch import WatchItem
from app.models.sim import SimPosition, SimTrade
from app.models.etf import EtfSpot, FundIndex
from app.models.tail_pick import TailPick
from app.models.morning_pick import MorningPick
from app.models.board import StockBoard
from app.models.dragon_pick import DragonPick
from app.models.rebound_watch import ReboundWatch
from app.models.rebound_trigger import ReboundTrigger
from app.models.rebound_skill import ReboundSkill
from app.models.emotion import EmotionDaily
from app.models.risk import CapitalLedger, EquitySnapshot, TradePlan
from app.models.market_struct import (
    ConceptDaily,
    ConceptEvent,
    LhbInstitution,
    LhbSeat,
    LhbStock,
    NorthFlowDaily,
)
from app.models.zt_pool import DtPool, ThsHot, ThsLimitUp, YztPool, ZbPool, ZtPool
from app.models.unlock import UnlockEvent
from app.models.pledge import PledgeDetail, PledgeProfile, PledgeRatio
from app.models.knowledge import StrategyKnowledge
from app.models.journal import TradeJournal
from app.models.news_flash import NewsFlash
from app.models.watch_pick import WatchPick
from app.models.real_position import RealPosition, RealTrade
from app.models.evolution import EvolutionSkill, StrategyEvolution
from app.models.master_strategy import EvolutionRound, MasterStrategy, StrategySkillWeight
from app.models.replay import StrategyEvolutionReplay
from app.models.concept import ConceptBoard, ConceptMember
from app.models.financial_factor import FinancialFactor
from app.models.fundamental_factor import FundamentalFactor
from app.models.financial_disclosure import FinancialForecast, FinancialExpress
from app.models.financial_statement import FinancialBalanceSheet, FinancialCashFlow
from app.models.consensus_forecast import ConsensusForecast
from app.models.model_judgment import ModelJudgment
from app.models.dq_certificate import DqCertificate
from app.models.factor_weight import FactorWeight
from app.models.weight_snapshot import WeightSnapshot
from app.models.governance_decision import GovernanceDecision, GovernanceDecisionAudit
from app.models.shadow_pick import ShadowPick
from app.models.regime_gate_shadow import RegimeGateShadow
from app.models.selection_run import SelectionRun
from app.models.decision_log import DecisionLog

__all__ = [
    "StockBasic",
    "KlineDaily",
    "KlineMinute",
    "BigDeal",
    "IndustryFlow",
    "NorthHold",
    "NorthSummary",
    "MarginDetail",
    "FuturesDaily",
    "MarketDaily",
    "IndicatorDaily",
    "AlertRule",
    "AlertRecord",
    "StockNews",
    "FinancialMetric",
    "ValuationDaily",
    "WinningPick",
    "WatchItem",
    "SimPosition",
    "SimTrade",
    "EtfSpot",
    "FundIndex",
    "TailPick",
    "MorningPick",
    "StockBoard",
    "DragonPick",
    "ReboundWatch",
    "ReboundTrigger",
    "ReboundSkill",
    "EmotionDaily",
    "CapitalLedger",
    "EquitySnapshot",
    "TradePlan",
    "ConceptDaily",
    "ConceptEvent",
    "LhbInstitution",
    "LhbSeat",
    "LhbStock",
    "NorthFlowDaily",
    "ZtPool",
    "ZbPool",
    "DtPool",
    "YztPool",
    "ThsLimitUp",
    "ThsHot",
    "UnlockEvent",
    "PledgeDetail",
    "PledgeProfile",
    "PledgeRatio",
    "StrategyKnowledge",
    "TradeJournal",
    "NewsFlash",
    "WatchPick",
    "RealPosition",
    "RealTrade",
    "StrategyEvolution",
    "EvolutionSkill",
    "MasterStrategy",
    "StrategySkillWeight",
    "EvolutionRound",
    "StrategyEvolutionReplay",
    "ConceptBoard",
    "ConceptMember",
    "FinancialFactor",
    "FundamentalFactor",
    "FinancialForecast",
    "FinancialExpress",
    "FinancialBalanceSheet",
    "FinancialCashFlow",
    "ConsensusForecast",
    "ModelJudgment",
    "DqCertificate",
    "FactorWeight",
    "WeightSnapshot",
    "GovernanceDecision",
    "GovernanceDecisionAudit",
    "ShadowPick",
    "RegimeGateShadow",
    "SelectionRun",
    "DecisionLog",
]

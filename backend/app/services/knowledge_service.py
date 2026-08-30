"""P3 战法知识库服务：内置 8 条游资心法，支持按流派检索。

SEED_KNOWLEDGE 提炼自《23 位游资心法》（youzi-skill.md），只取要点、不照抄原文。
DB 函数统一走 SessionLocal（测试 monkeypatch 到内存库）；首次读取时自动幂等写入。
"""
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.knowledge import StrategyKnowledge

logger = get_logger("knowledge", "calc")

# 素材来源（统一）
SOURCE = "23位游资心法(youzi-trading-skill)"

# 内置战法：key 唯一，sort_order 决定展示顺序（1..8）
SEED_KNOWLEDGE: list[dict] = [
    {
        "key": "dragon_main",
        "name": "龙头主升战法",
        "category": "龙头战法",
        "env": "市场存在明确热点题材，龙头已三连板启动、赚钱效应显现；只做主升浪，不做反抽与波动。",
        "trigger": "板块龙头确认主升浪启动，换手充分、对同板块带动效应明显。",
        "entry": "主升浪启动日重仓介入，等换手确认后再加仓。",
        "stop": "跌破启动平台即离场。",
        "exit": "出现筑顶信号或题材由强转弱时果断卖出。",
        "risk": "高位接盘风险大，龙头见顶后补跌幅度往往很深。",
        "source": SOURCE,
        "sort_order": 1,
    },
    {
        "key": "daban",
        "name": "打板战法",
        "category": "打板",
        "env": "情绪回暖或高潮期，涨停家数多、炸板率低、赚钱效应好。",
        "trigger": "题材够热、放量涨停，且为板块龙头或龙头接力。",
        "entry": "板上确认后打板，一字板不打。",
        "stop": "炸板快速处理，次日不反包即走。",
        "exit": "次日高开兑现，或冲高乏力时离场。",
        "risk": "分歧日炸板率高，慎打板。",
        "source": SOURCE,
        "sort_order": 2,
    },
    {
        "key": "chaodie",
        "name": "超跌反弹战法",
        "category": "低吸",
        "env": "弱势市场冰点，只做极度超跌之后的反弹。",
        "trigger": "三大信号之一：连续缩量止跌、缩量下跌后放量杀跌、放量小阳止跌。",
        "entry": "确认反弹再动手，轻仓试探。",
        "stop": "跌破前低即离场。",
        "exit": "反弹乏力即走，不恋战。",
        "risk": "阴跌不进场，越跌越买是大忌。",
        "source": SOURCE,
        "sort_order": 3,
    },
    {
        "key": "dixi_huicai",
        "name": "低吸回踩战法",
        "category": "低吸",
        "env": "强势龙头处于上升趋势中，趋势未坏。",
        "trigger": "龙头回踩关键均线或出现反包信号。",
        "entry": "突破回踩到位时低吸介入。",
        "stop": "支撑失守即离场。",
        "exit": "反包无力或趋势破坏时卖出。",
        "risk": "逆势接飞刀风险，需确认趋势未坏再低吸。",
        "source": SOURCE,
        "sort_order": 4,
    },
    {
        "key": "qushi",
        "name": "趋势狙击战法",
        "category": "趋势",
        "env": "产业主线明确，大市值个股趋势向上。",
        "trigger": "趋势启动信号确认，大资金开始布局。",
        "entry": "趋势确认后介入，可重仓持有数月。",
        "stop": "趋势坏掉先减仓。",
        "exit": "趋势破位离场。",
        "risk": "大市值波动慢，需要足够耐心。",
        "source": SOURCE,
        "sort_order": 5,
    },
    {
        "key": "qingxu",
        "name": "情绪周期心法",
        "category": "情绪",
        "env": "每日盘前判断市场强弱，理解情绪所处阶段。",
        "trigger": "看涨停家数、连板高度、昨日涨停表现三个指标。",
        "entry": "回暖试探、高潮积极、退潮空仓；三态仓位：强 60-80%、震荡 30-50%、弱 0-20%。",
        "stop": "情绪退潮无条件减仓。",
        "exit": "高潮期兑现利润。",
        "risk": "情绪指标滞后，容易高买低卖。",
        "source": SOURCE,
        "sort_order": 6,
    },
    {
        "key": "zhisun",
        "name": "止损铁律",
        "category": "纪律",
        "env": "适用于所有短线交易，是短线第一原则。",
        "trigger": "买入后出现亏损。",
        "entry": "不适用。",
        "stop": "亏损单不过夜、不补仓摊成本；盈亏不重要，对错才重要。",
        "exit": "按纪律无条件执行。",
        "risk": "侥幸心理是最大敌人。",
        "source": SOURCE,
        "sort_order": 7,
    },
    {
        "key": "fupan",
        "name": "每日复盘流程",
        "category": "纪律",
        "env": "看大盘强弱→看板块轮动→看龙头个股。",
        "trigger": "无（每日收盘后固定执行）。",
        "entry": "不适用。",
        "stop": "不适用。",
        "exit": "不适用。",
        "risk": "短线复盘选股最多看 20 只，聚焦强势股。",
        "source": SOURCE,
        "sort_order": 8,
    },
]


def _to_dict(row: StrategyKnowledge) -> dict:
    """ORM 行 → dict（含全部字段）。"""
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "category": row.category,
        "env": row.env,
        "trigger": row.trigger,
        "entry": row.entry,
        "stop": row.stop,
        "exit": row.exit,
        "risk": row.risk,
        "source": row.source,
        "sort_order": row.sort_order,
    }


def seed_knowledge_if_empty() -> int:
    """表为空时批量写入 SEED_KNOWLEDGE，返回插入条数；已有数据则返回 0（幂等）。"""
    db = SessionLocal()
    try:
        if db.query(StrategyKnowledge).count() > 0:
            return 0
        db.add_all([StrategyKnowledge(**item) for item in SEED_KNOWLEDGE])
        db.commit()
        logger.info("战法知识库初始化完成，写入 %d 条", len(SEED_KNOWLEDGE))
        return len(SEED_KNOWLEDGE)
    finally:
        db.close()


def get_knowledge(category: str = "") -> list[dict]:
    """查询全部（sort_order 升序）或按 category 过滤，返回 dict 列表（含全部字段）。

    首次读取时若表为空会自动写入内置战法（幂等），保证接口即有数据。
    """
    seed_knowledge_if_empty()
    db = SessionLocal()
    try:
        q = db.query(StrategyKnowledge)
        if category:
            q = q.filter(StrategyKnowledge.category == category)
        rows = q.order_by(StrategyKnowledge.sort_order.asc(), StrategyKnowledge.id.asc()).all()
        return [_to_dict(r) for r in rows]
    finally:
        db.close()

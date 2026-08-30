"""金融新闻情感分析引擎（规则式）。

流程：
1. 事件模式快速判定（强信号直接返回）
2. 词典窗口匹配：扫描文本中情感词，检查前 3 字符内否定词/程度副词
3. 累加极性分：Σ(词强度 × 程度倍数 × 否定反转)
4. 映射 -100~+100 与标签

用法：
    from app.collectors.sentiment import analyze
    score, label = analyze(title, summary)
"""
from app.collectors.sentiment_lexicon import (
    ADVERBS,
    EVENT_PATTERNS,
    NEGATION_WORDS,
    build_index,
)

_POS, _NEG = build_index()

# 负向词库（查找用）——否定词检查窗口
_LOOKUP_NEG = [w for w, _ in _NEG]


def analyze(title: str, summary: str = "") -> tuple[float, str]:
    """分析新闻情感。返回 (score -100~100, label)。

    标题权重高于摘要；但摘要中的强负面事件可压过标题正面（风控优先）。
    """
    title_score = _score_text(title)
    summary_score = _score_text(summary) if summary else 0.0

    # 摘要强负面事件覆盖（如标题"增持"但摘要实为"减持计划"）
    summary_neg = _strongest_negative(summary)
    if summary_neg is not None:
        return _clamp(summary_neg), _label(summary_neg)

    score = title_score * 1.5 + summary_score
    score = _clamp(score)
    return score, _label(score)


def _strongest_negative(text: str) -> float | None:
    """返回文本中最强的负面事件分；无则 None。"""
    if not text:
        return None
    negs = [base for e, base in EVENT_PATTERNS.items() if e in text and base < 0]
    if negs:
        return float(min(negs))
    return None


def _score_text(text: str) -> float:
    """单段文本情感分。"""
    if not text:
        return 0.0

    # 1. 事件模式：扫描文本中出现的所有强事件，负向优先、取绝对分最大者
    hits = [(e, base) for e, base in EVENT_PATTERNS.items() if e in text]
    if hits:
        # 负向事件优先；同向取绝对分最大
        negatives = [h for h in hits if h[1] < 0]
        if negatives:
            return float(min(negatives, key=lambda h: h[1])[1])
        return float(max(hits, key=lambda h: h[1])[1])

    # 2. 词典匹配
    score = 0.0
    matched_any = False
    for word, strength in _POS:
        for m in _find_all(text, word):
            score += _weighted(word, strength, text, m, positive=True)
            matched_any = True
    for word, strength in _NEG:
        for m in _find_all(text, word):
            score += _weighted(word, strength, text, m, positive=False)
            matched_any = True

    return score if matched_any else 0.0


def _weighted(word: str, strength: int, text: str, pos: int, positive: bool) -> float:
    """计算单个词匹配的加权分：极性 × 强度 × 程度副词 × 否定反转。"""
    # 前 4 字符窗口检查否定词
    window = text[max(0, pos - 4) : pos]
    negation = any(n in window for n in NEGATION_WORDS)

    # 程度副词（检查词前 2 字符）
    adverb_mult = 1.0
    for adv, mult in ADVERBS.items():
        if pos >= len(adv) and text[pos - len(adv) : pos] == adv:
            adverb_mult = mult
            break

    val = strength * adverb_mult
    if not positive:
        val = -val
    if negation:
        val = -val * 0.8  # 否定反转（轻微衰减避免过度翻转）
    return val


def _find_all(text: str, word: str) -> list[int]:
    """返回 word 在 text 中的所有出现位置。"""
    positions = []
    start = 0
    while True:
        idx = text.find(word, start)
        if idx == -1:
            break
        positions.append(idx)
        start = idx + len(word)
    return positions


def _label(score: float) -> str:
    if score > 15:
        return "利好"
    if score < -15:
        return "利空"
    return "中性"


def _clamp(v: float) -> float:
    return max(-100.0, min(100.0, v))

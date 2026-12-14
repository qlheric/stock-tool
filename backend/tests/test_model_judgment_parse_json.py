"""能红断言：模型答复被解释文字/代码块包裹时，仍必须抠得出 `target`。

背景（2026-11-04 老大批复）：
`daily_model_judgment._parse_json()` 原先只对**整段**做 `json.loads`；模型一旦在
JSON 前后多说一句（或加了 markdown 围栏），就退化成「target 留空、全文塞 logic」。
生产库已中两次（11-03、11-04：`model_judgment` 当日 claude 行 target='' 而 logic 有
500 字原文），表现为「claude 判断缺失」——看着像模型没答，其实答了没解析出来。

修法：先试整段；失败再用 `_extract_json_object()` 按大括号配对抠出对象再试；
两者都失败才退化为整体存 logic（不丢内容）。

红/绿判据：
  · 绿（现码）：前后有解释 ⇒ target/logic 正常抠出
  · 红（去掉大括号配对那一步）⇒ `test_prose_wrapped_json_extracts_target` 断言失败，实得 target=''
`test_truncated_still_degrades` 是**阴性对照**：真截断的 JSON 不许假装解析成功，
必须照旧退化（target 空、原文进 logic），防「把半截 JSON 硬凑成有效值」的假绿。
"""
from app.services.daily_model_judgment import _parse_json

_GOOD = (
    '{"target": "T", "logic": "L", "risk": "R", "strategy_advice": "S"}'
)


def test_plain_json_is_parsed():
    """基线：干净 JSON 正常解析。"""
    r = _parse_json(_GOOD)
    assert (r["target"], r["logic"], r["risk"], r["strategy_advice"]) == ("T", "L", "R", "S")


def test_prose_wrapped_json_extracts_target():
    """能红：JSON 前后有解释文字 ⇒ 仍要抠出 target（11-03/11-04 生产事故用例）。"""
    text = "好的，下面是今日判断：\n" + _GOOD + "\n以上，仅供参考。"
    r = _parse_json(text)
    assert r["target"] == "T", (
        f"前后有解释文字时 target 必须抠出来，实得 {r['target']!r}"
        "  —— 退化成 target='' 会被下游读成「claude 没给判断」"
    )
    assert r["logic"] == "L"


def test_fenced_json_extracts_target():
    """markdown 围栏包裹（模型最常见的输出形态）。"""
    r = _parse_json("```json\n" + _GOOD + "\n```")
    assert (r["target"], r["logic"]) == ("T", "L")


def test_brace_inside_string_not_broken():
    """字符串里含花括号时，大括号配对不得提前收口。"""
    r = _parse_json('{"target": "含 } 字符", "logic": "L", "risk": "R", "strategy_advice": "S"}')
    assert r["target"] == "含 } 字符", f"实得 {r['target']!r}"


def test_truncated_but_complete_fields_are_salvaged():
    """2026-11-27 加：JSON 被**截掉尾巴**但字段引号完整 ⇒ 必须救回 target（不许退化成空）。

    事故：11-27 claude 两次都在 `{"target": "...", "l` 处被上游截断（约 460 字），
    整段 JSON 永不闭合 ⇒ 旧逻辑退化 ⇒ target 空、看着像"模型没答"。
    修法：`_salvage_fields()` 逐字段正则抠取，不要求整段合法。
    """
    r = _parse_json('{"target": "T", "logic": "L", "risk": "R"')
    assert r["target"] == "T", f"字段完整应救回 target，实得 {r['target']!r}"
    assert r["logic"] == "L"
    assert r["risk"] == "R"


def test_truncated_mid_field_still_degrades():
    """阴性对照：截断在**字段值中间**（引号都没闭合）⇒ 照旧退化，不许硬凑。"""
    r = _parse_json('{"target": "T截断在中间')
    assert r["target"] == "", f"值未闭合不应产出 target，实得 {r['target']!r}"
    assert r["logic"].startswith('{"target"'), "原文必须保留进 logic（不丢内容）"


def test_empty_text_yields_empty():
    """空答复 ⇒ 全空，不抛异常。"""
    r = _parse_json("")
    assert all(r[k] == "" for k in ("target", "logic", "risk", "strategy_advice"))

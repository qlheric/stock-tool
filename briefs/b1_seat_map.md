# 任务 B1：龙虎榜席位→游资映射模块

你在为 G:\workagent1\stock-tool 项目（FastAPI + SQLite 的 A 股工具）写代码。**只使用 Read/Write/Edit 工具，禁止使用 Bash/终端**。只创建下列新文件，不得修改任何其他文件。

## 背景
项目已有龙虎榜数据表 `lhb_seat`（字段：seat_name 营业部全名、trade_date、buy_amount 等）。现要把"营业部名称 → 知名游资"映射做成模块。

参考文件（先读）：
- `G:\workagent1\stock-tool\skills-ref\uzi_seat_db_py.py`：22 位游资席位映射表（SEATS dict，含 seat 全名/风格 style/premium 溢价方向/fit_rules）
- `G:\workagent1\stock-tool\skills-ref\uzi-seat-encyclopedia.md`：语义说明
- 现有代码风格参考：`G:\workagent1\stock-tool\backend\app\services\market_struct_service.py`（纯函数风格）

## 要创建的文件

### 1) `G:\workagent1\stock-tool\backend\app\data\seat_map.py`
- 从 uzi_seat_db_py.py 的 SEATS 移植 20 位游资（**排除 `瑞鹤仙` 和 `鑫多多` 两条**——它们的 seats 关键词过宽会误伤）。
- 结构：`SEATS: dict[str, dict]`，键=游资名（章盟主、孙哥、赵老哥、佛山无影脚、炒股养家、陈小群、呼家楼、方新侠、作手新一、小鳄鱼、交易猿、毛老板、消闲派、拉萨天团、成都帮、苏南帮、宁波桑田路、六一中路、流沙河、古北路；北京炒家无固定席位也要保留并标注 seats=[""]），值含 `real_name`（无则省略）、`tier`、`style`、`premium`（无则 None）、`seats`（席位全名列表）。
- 文件头写清楚来源与免责："席位与游资对应关系来自社区整理（UZI-Skill，MIT），仅作研究参考，不构成投资建议"。
- 常量 `MATCH_WARN_2026 = "2026年起部分席位被用于'席位造神'营销，标签仅作参考"`（供前端免责展示，不必处理逻辑）。

### 2) `G:\workagent1\stock-tool\backend\app\services\seat_matcher.py`
纯函数（不碰数据库）：
- `match_seat(name: str) -> list[dict]`：给定一个营业部名称，返回命中的游资列表 `[{nick, style, premium}]`。匹配规则：SEATS[nick]["seats"] 中任一关键词 **in** name（子串包含）即命中；空关键词不参与匹配。
- `match_seats(names: list[str]) -> dict[str, list[dict]]`：批量版本，键=游资名，值=命中记录（每条含 `nick`、`seat_name` 原文）。
- `enrich_seats(seat_rows: list[dict]) -> list[dict]`：输入 lhb_seat 行（含 seat_name 键），为每行加 `youzi`（匹配到的游资名列表，可能为空列表）、`youzi_style`、`youzi_premium`；同时把整张表里命中的游资统计成 `summary: dict[nick, 命中席位列表]`？——不要 summary，保持纯行级。函数返回处理后的行列表。

### 3) `G:\workagent1\stock-tool\backend\tests\test_seat_matcher.py`
用 pytest 纯测试（不连库，参考 tests/test_market_struct.py 里纯函数测试风格）：
- 章盟主：`"国泰君安证券股份有限公司上海江苏路证券营业部"` → 命中含"章盟主"
- 陈小群：`"中国银河证券股份有限公司大连黄河路证券营业部"` → 命中"陈小群" 且 premium 为 next_day_57
- 拉萨天团：`"东方财富证券股份有限公司拉萨团结路第二证券营业部"` → 命中"拉萨天团" premium=negative
- 苏南帮：`"华泰证券股份有限公司无锡解放西路证券营业部"`（含"华泰证券股份有限公司无锡"）→ 命中"苏南帮"
- 未知席位 `"某某证券营业部"` → 空列表
- match_seats 批量：3 个名字 → 各游资分组正确
- enrich_seats：两行输入 → 输出带 youzi 字段且未命中行为空列表
- 验证 SEATS 中不含"瑞鹤仙"、"鑫多多"键

## 完成标准
写完后回复一行总结：创建的文件列表 + SEATS 游资数量 + 每个测试文件中的测试函数数。不要运行任何命令。

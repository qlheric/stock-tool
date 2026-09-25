# 前端 E2E 冒烟 SOP（stock-tool）

> 本文是 `smoke_test.py` / `backstop.py` / `ui20_*_shot.py` 的**前置条件与跑法**权威说明。
> 立此文档的原因：E2E 的前置是**隐性**的（环境变量 + 隔离栈 + 代理指向），
> 少任何一项都会**整轮归零且报错指向错误方向**——2026-09-12 已因此白跑一轮（坑 #73）。

## 一、前置清单（少一项就整轮归零）

| # | 前置 | 值 | 不满足的后果 |
|:-:|:--|:--|:--|
| 1 | **隔离后端** | 端口 `8766`，`DATABASE_URL` 指向 `data/stock_tool_test.db` | 无后端 → 所有路径 API 报错 |
| 2 | **dev server** | 端口 `5175`，**必须** `PROXY_TARGET=http://localhost:8766` | 不设则 `/api` 代理到 **8765 生产后端**（违反"测试打测试库"铁律） |
| 3 | **`PLAYWRIGHT_BROWSERS_PATH`** | `G:\Hermes\.ms-playwright` | **整轮静默全灭**——`chromium.launch()` 报 `Executable doesn't exist at %LOCALAPPDATA%\ms-playwright\...`，**报错指向的路径不是真因，真因是这个环境变量未被 shell 继承**（坑 #73） |
| 4 | **`E2E_TOKEN`** | 与后端 `ACCESS_TOKEN` 同值（下方示例用 `e2e-token`） | 视图接口全 401（pydantic-settings 空串=未设置，无法用空 env 关鉴权） |
| 5 | **文件落点隔离** | `STOCKTOOL_DATA_DIR` / `STOCKTOOL_LOG_DIR` → `logs_e2e\`（**由 §二·A 脚本自动设置**） | 不设则测试跑出的业务 JSON 落进**生产** `data/`——2026-09-18 18:03:18 实测 3 只写进 `data/microdragon/` |

> ✅ **前置 3 已自动化**：`smoke_test.py` 在 import playwright **之前**检测该 env，未设时自动兜底为
> `G:\Hermes\.ms-playwright` 并打一行 `[smoke] PLAYWRIGHT_BROWSERS_PATH 未设置，已兜底为 ...`。
> **看到这行 = 兜底生效了**；若兜底目录也不存在则不设，让 Playwright 按自身默认行为报错（不伪造路径）。

## 二、标准跑法（四步，可整段复制）

> ⚠ **第 1 步优先用 §二·A 的一键脚本**。下面这条手工命令**只隔离了数据库**——
> 业务文件仍会写进**生产 `data/`**（2026-09-18 实测泄漏，见 §二·A）。

```bash
# 1) 隔离后端 8766（测试库 + 关调度器 + 固定 token）—— 注意 MSYS_NO_PATHCONV 防 Git Bash 改写 URL
cd G:/workagent1/stock-tool/backend
MSYS_NO_PATHCONV=1 DATABASE_URL="sqlite:///G:/workagent1/stock-tool/data/stock_tool_test.db" \
  SCHEDULER_ENABLED=false ACCESS_TOKEN=e2e-token \
  ./.venv/Scripts/python.exe -m uvicorn app.main:app --port 8766 --host 127.0.0.1

# 2) dev server 5175，代理指向隔离后端（另开一个终端）
cd G:/workagent1/stock-tool/frontend
PROXY_TARGET=http://localhost:8766 ./node_modules/.bin/vite --port 5175 --strictPort

# 3) 跑冒烟（playwright 装在系统 python，不在 backend/.venv —— 别在生产 venv 上装包）
cd G:/workagent1/stock-tool
E2E_TOKEN=e2e-token BASE=http://localhost:5175 python frontend/e2e/smoke_test.py

# 4) 收工：kill 掉第 1、2 步起的两个进程（它们是我们起的临时隔离栈，不是生产服务）
```

## 二·A、一键起隔离栈（推荐）—— 带「生产 `data/` 零新件」断言

```powershell
cd G:\workagent1\stock-tool\frontend\e2e
.\start_isolated_backend.ps1            # 起 8766 隔离栈，前台占住一个终端
# 另开终端跑第 2、3 步；收工时 Ctrl+C（脚本会再断言一次并打印结果）
```

### 它为什么存在（**别把它当可选项**）

E2E 隔离实例过去**只隔离了「端口 + 数据库 + 调度器开关」——文件落点没隔离**。
结果是**测试跑出来的业务 JSON 写进了生产**：`2026-09-18 18:03:18` 实测有 **3 只**被写进
`data/microdragon/microdragon_2026-09-18.json`。这个洞**无归属方**（`backstop.py` 只管
浏览器侧），靠「人记得别写生产」= **迟早复发**。

所以本脚本做两件事，缺一不可：

1. **文件落点隔离**：置 `STOCKTOOL_DATA_DIR` / `STOCKTOOL_LOG_DIR` 指向 `logs_e2e\data`
   与 `logs_e2e\logs`（依赖 `backend/app/core/config.py` 的隔离入口）。
2. **写后断言（关键）**：起栈前对**生产 `data/`** 取快照（相对路径 + mtime + 字节），
   起栈后再取一次比对；出现**新增 / 修改**即**报警 + 杀掉刚起的进程 + `exit 1` 拒绝继续**。
   —— 把「记得别写生产」从**人的记忆**变成**机器的断言**。

### 反例测试（证明断言**有区分力**，不写生产盘、零副作用）

断言写成"永远 PASS"就等于没有断言。两条反例把**快照**这一个输入弄成**已知必假**，
因此**不需要往生产盘写任何东西**：

```powershell
.\start_isolated_backend.ps1 -AssertOnly                    # 阳性对照：应 OK 并打印件数，exit 0
.\start_isolated_backend.ps1 -AssertOnly -TamperDropEntry   # 反例 A：应 FAIL「新增 1 件」，exit 1
.\start_isolated_backend.ps1 -AssertOnly -TamperAlterEntry  # 反例 B：应 FAIL「修改 1 件」，exit 1
.\start_isolated_backend.ps1 -AssertOnly -TamperBoundary    # 反例 D：豁免边界两侧，exit 0
```

**反例 A/B 证的只是「快照↔盘」的比对逻辑**，它们**证不了豁免边界是否越界**——
豁免一旦写宽（吞掉非豁免件），断言会**静默失效**（`v1.8.19③`：静默型失效比误报危险一个量级）。

**反例 D 专证这一条**：走「合成 Now」通道（**不读、不写生产盘**），同一批里**两侧各证一次**：

- **D1** 注入**非豁免**假件 ⇒ 断言必须**仍报红**（豁免不得吞掉非豁免件）；
- **D2** 注入**豁免**假件 ⇒ 断言必须**不报红**（豁免确实生效，不是死代码）。

**缺任一侧即判边界有缺陷**。D1 那行 `FAIL` 是**预期输出**，判定以段末汇总行为准。
（若豁免集为空，D2 明示 `SKIP` 而非判 PASS —— 不假绿。）

2026-09-19 实测（用 `powershell.exe` 5.1 跑；脚本带 BOM，须以此引擎为准）：
阳性对照 `251 件 / 新增 0 / 修改 0`（exit 0）；反例 A `新增 1`、反例 B `修改 1` 均报红 exit 1；
反例 D 豁免集 = `[stock_tool_test.db, -wal, -shm, -journal]`，D1 拦截 ✅ / D2 豁免 1 件 ✅，exit 0。

### 已知残余（两条，**均已经 DSH 裁定**）

**其一 · 文件落点：测试库自身**（本段是**唯一**仍未隔离的**文件落点**口子）

`data\stock_tool_test.db`（2.6 GB，WAL 模式）按既有约定**就落在生产 `data\` 下**，
「打开连接」即会在同目录生成 `-wal` / `-shm`。脚本对**由 `-TestDb` 推导出的**这个库及其 sidecar
做豁免（不是手写白名单），否则断言**恒红**——恒红的断言等于没人看的断言。

- **DSH 裁定（2026-09-19）：本刻不移动。** 理由：移动 = 丢掉现状数据，且与 `1654` 单已裁的
  「换库暂停」方向重叠；**待「换库」重新开闸**（`1654` 甲案 + 全量 613 项跑完）时，
  把测试库移入隔离目录**并入那一批一起做**。
- **豁免边界由反例 D 看守**（见上节）—— 它防的正是「豁免写宽 ⇒ 断言静默失效」。

**其二 · 外部副作用：隔离实例仍会打外网**（**已知性质，非缺陷**）

`SCHEDULER_ENABLED=false` 只关**内部调度器**，**不关实时行情取数**：隔离后端起栈时
`spot_adapter` 仍会拉全市场实时行情（实测 **5,565 只**）与交易日历（`trade_calendar`）。
E2E 要测页面就得有实时行情，**这是设计需要**；但**代价必须写明**：

- 隔离实例**会消耗外部数据配额** ⇒ **禁止长时间挂着跑**；
- 因此 §二 第 4 步「收工 kill 掉隔离栈」是**硬要求**，不是可选项。

（本条与「其一」同段登记、**不另开单** —— DSH 2026-09-19 裁定。）

## 三、交易日 / 非交易日口径

- 脚本先问后端权威日历 `is_trade_day`（**含节假日，不按周几硬判**）：
  - **交易日** → 正常跑 5 条路径；
  - **非交易日** → 输出 `SKIP(非交易日)` 并 **退出 0**（主页当日行情区按设计不渲染，跑出来的失败是假红）。
- **周末/节假日也要跑可用性**：加 `force=1` 强制跑，输出落 `logs/e2e_smoke_out.txt` 并**注明 `force=1`**。
  - 已知**必然假红**：非交易日跑 `force=1` 时「主页」必 FAIL（等 `text=市场情绪周期` 超时），其余 4 条应全绿、退出码 `1`。**这是形态正常，不是回归**。
- 探测失败（后端没起/超时）→ **按交易日照常跑**（宁可跑出真失败，也不把真问题掩盖成 SKIP）。

## 四、退出码与产出

| 退出码 | 含义 |
|:--:|:--|
| `0` | 全通过（含 `SKIP(非交易日)`） |
| `1` | 有失败（含非交易日 `force=1` 时主页的已知假红） |

- 冒烟输出：`logs/e2e_smoke_out.txt`
- 视觉基线：`frontend/e2e/backstop/baseline/`、测试报告 `backstop/test_report*`
- 截图：`frontend/e2e/ui20-p0/`、`ui20-p1/`、`ui20-e3/`

## 五、端口口径（全目录统一为 5175）

`5175` = E2E 标准 dev server 端口（以 `--port 5175 --strictPort` 显式起）。
本目录所有脚本的默认值/注释已统一为 5175（2026-09-12 修正：`backstop.py` 原写 5173 但 5173 无监听、
`ui20_p0_shot.py` 原写 5174；两处都会让人按文档跑却连不上）。
**跑隔离栈时若端口被占，用 `BASE` / `BACKSTOP_BASE` 覆盖，不要改脚本默认值。**

## 六、可复用踩坑（Playwright 侧，均为实测，非推断）

| # | 坑 | 症状 | 正解 |
|:-:|:--|:--|:--|
| #74 | `page.route(pattern, lambda route, _p=payload: ...)` —— 想用默认参数固定闭包 | handler **静默失效**、请求打回真实后端，症状是**全部超时**（不报 handler 自身的错，报错指向「页面没渲染出来」） | Playwright 以 `(route, request)` **两个位置参数**回调，那个默认参数会被 `request` 顶掉。**必须用工厂闭包**：`def _mk(payload): def h(route): ...; return h`（见 `mock_state_test.py:_fixture` / `backstop.py:_mock_env`） |
| #75 | `page.screenshot(clip=...)` **不带** `full_page=True` | 裁剪框与**视口求交** ⇒ 只截到视口内的那一块（实测：目标表在 y=861、视口 900 ⇒ **只得到 39 px 的表头**，全表丢失），且**不报错** | 限高截图一律 `page.screenshot(full_page=True, clip={...})`；并**写后核对 PNG 尺寸**（`backstop.py:_png_size`），否则「断言全绿 + 像素比对 0.000% 通过」而盘上的图是垃圾 |
| #76 | 把**像素基线**当作甲案（注入类）的判据 | 像素基线只延展纵向，「该出现而未出现」**天然漏报**；超长页面还会触到 Chromium 单图上限（约 16384 px）而**基线自身失真** | 甲案的真判据是 **DOM 断言**（`backstop.py:E6_ASSERTS`），像素基线只作回归兜底；每条断言配**阳性对照**（同批跑一个「已知不该命中」的输入） |

> 另一条通用口径：**「回归跑出 0.000%」本身不是证据** —— 必须同批证伪一次
> （摘掉注入再跑，应爆表或采集失败），否则那 0.000% 可能是恒真读数。
> 量具：`00-Inbox/Drafts/2026-09-19-r258-inject-oracle-claude.py`。


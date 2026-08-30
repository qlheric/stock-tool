# 任务 B6（Claude 执行）：市场结构页新增「涨停池」Tab + 概念热度页加「同花顺热点」面板

请 Claude 完成以下前端改造。**只允许使用 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止修改简报未列出的文件。**

## 背景
项目前端在 `G:\workagent1\stock-tool\frontend\src`。已有页面 `components/MarketStructPage.tsx`（四个 Tab：龙虎榜/概念热度/北向资金/连板梯队）。后端已就绪的新接口：
- `GET /api/v1/market-struct/zt-pools` 返回 `{trade_date, zt:[], zb:[], dt:[], sentiment:{zt_count,zb_count,dt_count,break_rate,max_height,ladder,promote_rate}}`
- `GET /api/v1/market-struct/concepts` 已返回 `heat_top/heat_bottom/events`，现需新增同花顺热点展示——**注意：后端暂未提供热点接口，本任务只写前端组件与渲染逻辑，数据通过已有的 `api.marketConcepts()` 拿不到热点**。因此改为：新建独立组件文件 `components/ThsHotPanel.tsx`，内部自行 `fetch('/api/v1/market-struct/ths-hot')` 拉取（后端下轮补该接口，返回 `{trade_date, items:[{symbol,name,pct,reason,turnover,amount,dde_net,market}]}`），失败时静默显示"暂无数据"。api 调用方式参考项目 `frontend/src/api/client.ts` 的 `get` 与 token 处理——**为保持一致，直接在 client.ts 里加一个 `marketThsHot()` 函数和 `ThsHotData` 类型**（允许修改 client.ts）。

## 要做的事

### 1) 修改 `frontend/src/api/client.ts`（允许改）
在 api 对象里加：`marketThsHot: () => get<ThsHotData>('/api/v1/market-struct/ths-hot')`
在文件末尾类型区加：
```ts
export interface ThsHotItem { symbol: string; name: string; pct: number | null; reason: string; turnover: number | null; amount: number | null; dde_net: number | null; market: string }
export interface ThsHotData { trade_date?: string; items: ThsHotItem[] }
```

### 2) 修改 `frontend/src/components/MarketStructPage.tsx`（允许改）
- Tab 类型加 `'ztpool'`，tabs 数组加 `['ztpool', '涨停池']`（放在连板梯队之前），渲染处加 `{tab === 'ztpool' && <ZtPoolTab onPick={onPick} />}`
- 新增内部组件 `ZtPoolTab({ onPick })`：调用 `api.marketZtPools()`，展示：
  - 顶部情绪速算卡（复用 .bt-stats）：涨停/炸板/跌停家数、炸板率、最高板、晋级率；梯队分布 sentiment.ladder 用 chips 显示"2板×N"（复用 .ladder-chip.base 样式，不可点击）
  - 三个表格（复用 .screener-table/.srow，表头用 .srow.thead）：涨停池（名称|涨跌|板数|封板时间|炸板次数|板型|题材 reason，行可点击 onPick）、炸板池（名称|涨跌|炸板次数|振幅|行业）、跌停池（名称|涨跌|连续跌停|开板次数|行业）
  - 空数据时显示 muted 提示；错误显示 .error-banner
- 概念热度 Tab（ConceptsTab）内新增 `ThsHotPanel` 组件：调用 `api.marketThsHot()`，显示"当日强势股·题材归因（同花顺人工标签）"表：名称|涨幅|换手|题材归因（reason 完整显示，勿截断），行不可点击（无 onPick 依赖）；数据加载失败静默显示"暂无数据"。

## 风格约束
- 严格沿用现有组件/类名/内联 gridTemplateColumns 风格；颜色类 cls()/up/down/flat；金额格式化可用已有 yi() 或直接 fmt()。
- 不新增 CSS 类（全部复用现有样式），不修改 index.css。
- 不运行任何命令、不 import 未用类型。TS 严格模式（tsc -b 会校验），确保无类型错误：所有 api 返回字段用可选链/缺省处理。

## 完成标准
回复一行总结：修改/新建的文件列表 + ZtPoolTab 展示的区块数 + ThsHotPanel 的数据来源说明。不要运行命令。

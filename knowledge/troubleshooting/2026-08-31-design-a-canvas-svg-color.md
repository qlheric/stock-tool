---
date: 2026-08-31
tags:
  - 设计规范
  - canvas
  - svg
  - css变量
  - 火焰渐变
  - lightweight-charts
  - 踩坑
summary: 前端设计规范批次1实施踩坑：lightweight-charts canvas 颜色不能用 CSS var()（须用 token 对应
  hex）；TempGauge 温度计火焰渐变为专用连续色，不应机械映射到语义 token。给后续 P2 情绪仪表盘（SVG）的规则参考。
related:
  - design-spec-direction-a
---
# 设计规范批次1踩坑：canvas 不能用 var() / SVG 火焰渐变为专用色

## 背景
豆包设计规范 `00-Inbox/Pending-Review/2026-08-31-design-spec-direction-a-doubao.md` 批次1（P0-3）要求「TSX 内联硬编码颜色 → 语义 token」，原文写的是 `#4da3ff→var(--info)` 等。实施时发现两处技术边界，豆包规范（不写代码）未覆盖。

## 坑 1：canvas 颜色不能用 CSS 变量
- **现象**：`KlineChart.tsx` 的 K 线/指标线用 lightweight-charts 库，其 `color` 参数最终传给 canvas 2D 的 `fillStyle`/`strokeStyle`。若直接写 `var(--info)`，canvas 不经过 CSS 解析层，变量不生效，图表线会失效/变黑。
- **根因**：CSS 自定义属性 `var()` 只在 DOM / 样式表里被 CSS 引擎解析；canvas 的绘图上下文只认具体颜色值（hex/rgb/rgba）。
- **处理**：canvas 颜色一律用 token 对应的 **hex 值**（等价替换），不用 `var()`。批次1 映射：`#4da3ff→#6ba8e8`(info)、`#f59e0b→#e8a84d`(warning)、`#e879f9/#b197fc→#c9a962`(accent)、蜡烛图涨跌色 `#ff4d5e→#e85d6e` / `#26d07c→#2dd4a0`(=--up/--down hex)。
- **规则**：DOM 内联 `style={{color:...}}` 用 `var(--token)`；canvas / lightweight-charts / SVG `stroke`/`stopColor` 属性用 token 的 hex 值。改之前先判断渲染层。

## 坑 2：火焰/温度渐变为专用连续色，勿映射语义 token
- **现象**：规范 P0-3 把 `#ff9a3c`（橙）机械归入「→var(--warning)」。
- **根因**：`TempGauge.tsx` 的温度计用「暗红→橙→亮黄→白热」四段连续渐变（`#7a2d1e→#e8501a→#ff9a3c→#ffd98a`）表达温度高低，`#ff9a3c` 是高温段而非「警告」语义，`#ffd98a` 是白热段。硬改成 `--warning`(#e8a84d 偏暗橙) 会打断渐变连续感。
- **处理**：本次**保留不改**，已写入交付报告「后续建议」等 DSH 拍板（保留专用色 / 或单独定火焰色 token）。

## 结论（给后续批次，尤其 P2-1 情绪仪表盘 SVG 圆环）
1. 区分「语义色」（涨跌/信息/警告/强调）与「数据可视化专用连续色」（火焰、圆环渐变）——前者统一 token，后者保留专用配色。
2. 改颜色前先定位渲染层：DOM→`var()`；canvas/SVG attr→hex 值。
3. 圆环情绪仪表盘（规范 3.4）若用 SVG `stroke` 填色，按分数分段的颜色是「数据语义」不是 UI 语义，P2 实施时 DSH 已备注会复核配色映射（见规范审核记录）。

## 关联
- 设计规范：`00-Inbox/Pending-Review/2026-08-31-design-spec-direction-a-doubao.md`
- 交付报告：`00-Inbox/Pending-Review/2026-08-31-design-batch1-claude.md`

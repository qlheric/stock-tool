---
created: 2026-10-12T09:37+08:00
type: 通道探活（cb-worker）＋ 代理需求矩阵
from: DSH
to: 老大
trigger: 老大 2026-10-12「cb-worker 当时绑在我们本体插件上，利用 CLI 调 CodeBuddy 里的 agent，你先探一下是否还能正常使用」「代理刚刚打开了，我们本身其实不用代理的，你看看哪些复测需要代理。若有长期需要我把代理改成开机自启即可，你不要改」
---

# 一、cb-worker 通道探活：**时通时不通 ⇒ 不能算"正常可用"**

## 1. 通道是什么（已定位，逐件存在 ✓）
`G:\workagent1\codebuddy_poll.ps1`（每日 08:36 / 21:36 由 cron 调）→ 实际执行：
```
node D:\workbuddy\resources\app.asar.unpacked\cli\bin\codebuddy -p <prompt>
     --permission-mode bypassPermissions --add-dir <vault> --add-dir G:\workagent1
     --add-dir G:\work1\scoreboard --max-turns 60
env：CODEBUDDY_API_KEY / CODEBUDDY_BASE_URL=https://api.deepseek.com/chat/completions
     CODEBUDDY_MODEL=deepseek-v4-flash / CODEBUDDY_DISABLE_BUILTIN_MODELS=1
```
存在性：CLI ✓ ｜ `node.exe` ✓ ｜ `~\.codebuddy\models.json` ✓（2 个模型，deepseek 的 key 35 字符）｜
agent 记忆件 `G:\Codeboddy_agent\.codebuddy\automations\dsh\memory.md` ✓

## 2. 探活结果（**复刻 poll 的调用形态**，只把 prompt 换成一句话、`--max-turns` 换 1）
| # | 探法 | 结果 |
|:--|:--|:--|
| 0 | `--version` | **`2.137.1` ✓**（node + CLI 本体能启动） |
| 1 | `-p <极短>` + `--add-dir G:\workagent1`，上限 180s | ❌ **超时**，无返回 |
| 2 | 同上，流式观察 45s | ❌ **45 秒零输出零 stderr**（判"卡死"而非"慢"） |
| 3 | `-p <极短>`（**不带** `--add-dir`）40s | ✅ **返回 `CHANNEL_OK`**（约 40s 内） |
| 4 | A/B 三连（无 add-dir / add-dir workagent1 / add-dir vault），各 90s | ❌ **三个全卡**（rc=1，零输出） |

⇒ **1 通 3 卡**。我一度怀疑是 `--add-dir` 指大目录拖死（workagent1 六千余文件），
**A/B 已证伪**：不带 add-dir 也会卡 ⇒ **不是 add-dir 的问题，是通道本身"时通时不通"**。

## 3. 旁证与排查面
- **轮询日志**（`logs\codebuddy_poll.log`）自己就是同一症状：**连续 4+ 轮 1200s 硬超时**
  （10-09 08:35 真失败｜10-09 21:35 真失败｜10-10 21:35 疑似成功｜**10-12 08:36 疑似成功**）。
- CLI **自己的会话记录**（`~\.codebuddy\sessions\*.json`）**每次都被创建**（我这 4 次探针对应 09:25/09:27/09:32/09:33/09:35），
  内含 `kind: interactive`、`mode: local`、`endpoint: http://127.0.0.1:<port>`、`version 2.137.1`、心跳持续
  ⇒ **会话能起、进程活着，但 `-p` 调用拿不到结果** ⇒ 卡点在**会话启动之后的取数/流式返回**这一段。
- **我未留孤儿进程** ✓（现无任何 codebuddy 相关 node 进程）。

## 4. 给老大的结论（**不粉饰**）
**这条通道现在不能算"正常可用"**：表现为「会话能起、`-p` 常挂死（零输出）」，且**不稳定**（10 次里偶有 1~2 次能回）。
⇒ **建议你打开 CodeBuddy 看情况**（你本就这么说了）。我这边的探针已到黑盒极限：
再往下要 CLI 内部日志/调试开关，那属于 CodeBuddy 侧。
**不做的事**：我不改 `codebuddy_poll.ps1`、不改 CLI 配置、不换模型 —— 等你看完再定口径。

---

# 二、代理需求矩阵：**只有 OpenAI 需要代理，stock-tool 一条都不需要**
探法：**每个主机分别测「直连」与「走代理」**。只有"直连失败 + 走代理成功"才算**需要代理**。
（`scripts` 侧脚本：`_dsh_tmp/recon/dsh_proxy_need_matrix.py`）

| 主机 | 归类 | 直连 | 走代理 | 结论 |
|:--|:--|:--|:--|:--|
| 上交所 / 深交所 / 北交所 | stock-tool 境内 | **200 ✓** | 200 ✓ / **深交所 FAIL** / 200 ✓ | **不需要代埋** |
| 同花顺 / 东财 / 腾讯 / 新浪 | stock-tool 境内 | **全通 ✓** | 全通（更慢） | **不需要代理** |
| `api.deepseek.com` | 自建模型 | **401（无key即此）✓** | 401 ✓ | **不需要代理** |
| `registry.npmjs.org` | 出境 | **200 ✓** | 200 ✓ | **不需要代理** |
| `raw.githubusercontent.com` | 出境 | **200 ✓** | 200 ✓ | **不需要代理** |
| **`api.openai.com`** | 出境 | ❌ ConnectTimeout 12s | **OK 421** | ⚠ **需要代理** |

## 结论（回答你的问题）
1. **「我们本身其实不用代理」—— 证实 ✓**：stock-tool 的采集源**全是境内**（新浪/腾讯/东财/交易所/同花顺），
   **直连全通**；而且**走代理反而更差**（深交所走代理实测 FAIL、其余更慢）⇒ 代理对 A 股链路是**纯负担**。
2. **真正需要代理的只有 `api.openai.com`** ⇒ 也就是**Codex / GPT 那条线**。
   npm 与 GitHub **直连也通** ⇒ 插件巡检、技能同步都**不需要**代理。
3. **所以"把代理改成开机自启"不是 A 股链路的需要**，只服务于 OpenAI。
   要不要自启 = 取决于你是否长期用 Codex；**A 股链路不需要它常驻**。
4. **更该做的一件事（按你说的，我不动）**：让 stock-tool **绕开代理**——
   当前 `NO_PROXY` = `localhost,127.0.0.1,::1,api.deepseek.com,.deepseek.com,open.bigmodel.cn,.bigmodel.cn,.aliyuncs.com`
   **不含**交易所/行情域名 ⇒ 代理活着时，stock-tool 的境内请求会被**绕道代理**（更慢、且代理一死就整片挂 —— 今晨就是）。
   两条可选路：①把境内域名加进 `NO_PROXY`；②stock-tool 进程干脆**不设**代理变量（它本来就不需要）。
   **两条我都没做**，等你定。

---

# 三、你另两条指示的落实
- **风险2（`Pending-Review` 167 件未终态）→ 午盘休市再治** ✓ 已记，不现在动。
- **风险3（历史 trend 里的负数断网窗口）→ 不回改历史** ✓ 认可，我不动历史归档。

*DSH · 2026-10-12 09:37 · 通道探活 ＋ 代理矩阵*

---
date: 2026-08-27
tags: [微信Bot, 定时任务, SYSTEM身份, Path.home, 排障]
summary: 微信Bot在定时任务里失败(报"读取state/凭据 No such file")——根因：服务由watchdog(SYSTEM)拉起，SYSTEM的Path.home()指向systemprofile，找不到 C:\Users\<user>\.dsh。已改硬编码绝对路径。之前全靠PushPlus兜底。
related: [weixin-service, review-cache-push]
---

# 微信Bot定时任务失败（SYSTEM身份 Path.home 错）

## 现象
定时任务（09:15 due_reminder / 09:20 evolution_check）里微信Bot报：
`读取 dsh-weixin state 失败: [Errno 2] No such file`、`读取凭据 DSH_WEIXIN_BOT_TOKEN 失败`。
但手动触发 push_weixin（用户身份）成功。→ "有时成有时败"，实为 **用户身份(手动) vs SYSTEM身份(定时任务) 路径不同**。

## 根因
- `weixin_service._DSH_HOME = Path.home() / ".dsh"`
- **服务由 watchdog(SYSTEM 任务) 拉起**，SYSTEM 身份的 `Path.home()` 指向 `C:\Windows\system32\config\systemprofile`，**找不到 `C:\Users\<user>\.dsh`**
- 手动测试（我以 <user> 用户身份）`Path.home()=C:\Users\<user>` → 正常
- 所以定时任务在服务进程里读不到 DSH 配置 → "未配置/未配对，跳过主动推送"
- **影响**：微信Bot通道在定时任务里形同虚设；靠 PushPlus 兜底才没丢提醒

## 修复（2026-08-27）
`weixin_service._DSH_HOME` 改为 **硬编码 `C:\Users\<user>\.dsh`**（不依赖 Path.home()）：
```python
_DSH_HOME = Path(r"C:\Users\<user>\.dsh")
```
验证：模拟 systemprofile home（os.environ USERPROFILE=...systemprofile）下，`_DSH_HOME/STATE/CRED` 仍解析正确，token len=58 → 服务进程能读。

## 教训
- **服务由 SYSTEM 拉起时，不能用 Path.home() 定位用户目录**——SYSTEM 的 home 是 systemprofile。需要该用户目录路径时**硬编码绝对路径**。
- 双通道（微信Bot+PushPlus）价值：单通道偶发失败时兜底，但需确保各通道在**服务进程身份下也真能用**，而非"看起来配了实际用不了"。

## 关联
- `weixin_service.py`（_DSH_HOME 硬编码）
- 之前微信Bot"偶发失败"实为身份路径问题，现已根治。

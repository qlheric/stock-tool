"""全局配置。

优先级：环境变量 > .env 文件 > 代码默认值。
（pydantic-settings 的字段名自动映射为环境变量，如 database_url -> DATABASE_URL）
"""
import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 目录约定：config.py 位于 backend/app/core/，向上三级是 backend/，再上一级是项目根（stock-tool/）
BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

# ── E2E 隔离入口（2026-09-19 派单 20260919-1142）────────────────────────────
# 为什么有这两行：E2E 隔离实例过去只隔离了「端口 + 数据库 + 调度器开关」，**文件落点没隔离**，
# 于是测试跑出的业务 JSON 会写进**生产** data/（2026-09-18 18:03:18 实测 3 只写进
# data/microdragon/microdragon_2026-09-18.json）。这里把两个路径常量改成「环境变量优先」，
# 隔离栈只需置 STOCKTOOL_DATA_DIR / STOCKTOOL_LOG_DIR 即可连文件落点一起隔离。
# 未设置（或设为空串，与 pydantic-settings「空串=未设置」口径一致）时，取值与改前**逐字节相同**。
# 命名沿用本仓库既有 STOCKTOOL_* 前缀（STOCKTOOL_CONSOLE / STOCKTOOL_TQDM）。
# ⚠ 只覆盖这两个常量，不动 PROJECT_ROOT 与 backups/ 等其它路径。
# 兼容别名：LOG_DIR（pydantic 的 log_dir 字段本就映射 LOG_DIR 环境变量，此处取同值以免两者分叉）。
DATA_DIR = Path(os.environ.get("STOCKTOOL_DATA_DIR") or (PROJECT_ROOT / "data"))
LOG_DIR = Path(
    os.environ.get("STOCKTOOL_LOG_DIR") or os.environ.get("LOG_DIR") or (PROJECT_ROOT / "logs")
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 应用
    app_name: str = "股票智能监控 · 选股 · 波段交易辅助工具"
    debug: bool = True
    api_prefix: str = "/api/v1"

    # 数据库（默认 SQLite 绝对路径，起步阶段零运维）
    database_url: str = f"sqlite:///{(DATA_DIR / 'stock_tool.db').as_posix()}"

    # 日志
    log_dir: Path = LOG_DIR
    log_level: str = "INFO"

    # CORS（开发期前端地址）
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # 数据源 Token（步骤 2 起使用）
    tushare_token: str = ""

    # 定时调度器开关（测试/开发时可关闭避免误触发网络请求）
    scheduler_enabled: bool = True

    # 启动补列自愈闸门（灰度 · 默认关闭）：置 on/1/true/yes 才在启动时自动 ADD COLUMN 补缺列
    # 见 app/core/schema_selfheal.py —— 生产默认关，需 DSH 批准后改 .env 才开
    schema_selfheal: bool = False

    # D1 Phase 4 按板块回放参数进化（**落地不激活** · 默认关闭）：
    # 见 services/strategy_evolve_params.py —— 开启才按 (环境, 板块, 策略) 分组搜参并落 board 行；
    # 关闭态与改动前**逐字节等价**（strategy_parameter 只出现 board='全部' 的行）。
    # 激活方式：门槛自检（口径 B：某板块×策略回填样本 ≥30）破门槛后由 DSH 决定改 .env。
    phase4_board_params: bool = False

    # E3 真样本外切分（2026-12-16 全量审查收口）：原只由 watchdog 给 uvicorn 注入 env=E3_TRUE_OOS_SPLIT=1，
    # 离线脚本（os.environ 无该键）读不到 ⇒ 双口径。现 oos_split.true_oos_split_enabled() 先看 env（兼容原测试与
    # watchdog），env 未设时回退本字段。默认 False（不改变任何既有行为）；要全局激活在项目环境文件里设 true。
    e3_true_oos_split: bool = False

    # B4 拥挤度开关（2026-12-16，默认关）：开=拥挤板块候选 position_cap 5.0→2.5；关=只读接口可查、选股行为不变
    crowding_gate_enabled: bool = False

    # 预警邮件推送（可选，不配置则仅站内）
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    alert_email: str = ""

    # 企业微信机器人 Webhook（可选）
    wecom_webhook: str = ""

    # 个人微信推送（可选，配置任一即启用；多配置则都推）
    # PushPlus: https://www.pushplus.plus 扫码绑定后获取 token
    pushplus_token: str = ""
    # Server酱: https://sct.ftqq.com 微信扫码登录后获取 SendKey
    serverchan_key: str = ""
    # WxPusher: https://wxpusher.zjiecode.com 扫码关注应用后获取 appToken（uid 可选）
    wxpusher_token: str = ""
    wxpusher_uid: str = ""

    # 访问口令（可选）：非空则启用鉴权，所有 API 需带 ?token= 或 Authorization 头
    # 手机/局域网部署时建议设置，防止同 WiFi 他人访问你的数据
    access_token: str = ""


settings = Settings()

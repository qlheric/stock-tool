"""全局配置。

优先级：环境变量 > .env 文件 > 代码默认值。
（pydantic-settings 的字段名自动映射为环境变量，如 database_url -> DATABASE_URL）
"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 目录约定：config.py 位于 backend/app/core/，向上三级是 backend/，再上一级是项目根（stock-tool/）
BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
DATA_DIR = PROJECT_ROOT / "data"
LOG_DIR = PROJECT_ROOT / "logs"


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

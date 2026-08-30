# app 包入口：导入全局超时补丁（服务进程与所有脚本共用）
from app.collectors import _timeout_patch  # noqa: F401

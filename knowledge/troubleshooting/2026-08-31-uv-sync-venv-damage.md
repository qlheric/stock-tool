# 2026-08-31 uv sync 削毁生产 venv 事故（高危，已修复）

## 一句话
Claude 为跑 pytest 执行 `uv sync`，**打在了正被生产服务（PID 47260）占用的 `backend/.venv` 上**，削掉了 pydantic/uvicorn/akshare/APScheduler 等未写入 pyproject 的运行时包。服务未重启所以表面无恙，**若 21:33 部署重启必挂**。DSH 发现后原地手术修复，21:33 部署无虞。

## 症状（Claude 侧）
- `.venv` 缺 `pydantic`：`import fastapi` 报 `No module named 'pydantic'`
- `uv sync` 报 os error 5 拒绝访问：`bottleneck/move.cp314-win_amd64.pyd`、`pydantic_core/_pydantic_core.cp314-win_amd64.pyd` 被运行中的服务进程锁定

## 根因（两层）
1. **pyproject 依赖声明不全**：`dependencies` 只有 fastapi/uvicorn/sqlalchemy/pydantic/pydantic-settings + dev 的 pytest/httpx。运行时真实需要的 akshare/tushare/APScheduler/empyrical/qrcode/optuna/pandas 等**全部未声明**（历史手工 pip 安装）。`uv sync` 会按 lock 清除一切未声明包。
2. **在生产 venv 上做环境操作**：服务进程（uvicorn, PID 47260）运行时锁定已加载的 .pyd 文件，uv 卸载旧包→装新包的过程中撞锁中止，留下**半同步残废 venv**。

## 受损清单（DSH 排查确认）
- 被整包删除：pydantic、uvicorn、akshare、APScheduler
- 空壳目录症（__init__.py 被删、.pyd 幸存）：pydantic_core、bottleneck
- dist-info 缺失（文件幸存、可 import、查不了元数据）：empyrical、frozendict

## 修复手术（DSH，20:26-20:40，服务全程未停）
1. `pip install pydantic-core==2.46.4 pydantic uvicorn[standard] akshare APScheduler` → resolver 见 core 2.46.4 已装即跳过重装（绕开文件锁），自动配对 pydantic 2.13.4
2. pydantic_core / bottleneck：下载**同版本 wheel**，解压后只复制非 .pyd 文件（`__init__.py` 等）回 site-packages——**不碰被锁的 .pyd**
3. frozendict 整包重装补齐元数据；empyrical 无 wheel（老包 sdist 在 Py3.14 构建失败），文件齐全仅缺 dist-info，app 只 import 不查元数据 → 容忍
4. 验证：核心包全量 import ✅ → `import app.main` ✅ → pytest test_health+test_due_reminder 4 passed ✅ → 8766 验证实例 health/market-overview/journal-loss-attribution/emotion-today 全部 200 真实数据 ✅

## 铁律（写入 AGENTS.md + CLAUDE.md）
1. **生产服务运行期间，任何 AI 禁止在 `backend/.venv` 上执行 `uv sync`/`pip install -r`/`uv pip sync` 等会改环境的操作**。缺包找 DSH，DSH 按"同版本 wheel 只补文件"手术处理。
2. 跑测试用现有 venv + `DATABASE_URL` 指向测试库即可（隔离库回归流程），**不需要**动环境。
3. 生产服务 PID = 心跳标记 `logs/scheduler_alive.txt` 里的 pid（本次为 47260），**绝不能 kill**。
4. 待办：把 akshare/tushare/APScheduler 等运行时依赖补进 pyproject，生成并提交 uv.lock，根治此坑。

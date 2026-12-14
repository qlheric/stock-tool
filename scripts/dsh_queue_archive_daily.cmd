@echo off
chcp 65001 >nul
REM 派单队列归档·每日（2026-11-09 建）：dsh-cron 的 type=python 只吃「脚本路径」、不解析命令行参数，
REM 原任务 prompt 写成「dsh_queue_archive.py --apply」⇒ 运行时把整串当文件名 ⇒ 每天 error（130ms 即退）。
REM 改法：本 cmd 包一层，参数在这里给死；cron 任务改成 type=script 指向本文件。
"G:\workagent1\stock-tool\backend\.venv\Scripts\python.exe" -X utf8 "G:\workagent1\stock-tool\scripts\dsh_queue_archive.py" --apply
exit /b %ERRORLEVEL%

"""mootdx（通达信 TCP）连通性验证脚本 —— 请在【正常终端/家庭网络】下运行。

DSH 沙箱内 TCP 7709 可连但二进制取数为空；本脚本在真实网络验证官方主站。
可用后即作为不封 IP 的 K 线/盘口/财务快照主备源（见 README「数据源强化」）。

用法（任选）：
    方式A：双击 scripts\\verify_mootdx.bat
    方式B：G:\\workagent1\\stock-tool\\backend\\.venv\\Scripts\\python.exe G:\\workagent1\\stock-tool\\backend\\scripts\\verify_mootdx.py
"""
import socket
import sys

try:
    sys.stdout.reconfigure(errors="replace")  # 防 GBK 终端遇特殊字符崩溃
except Exception:
    pass

from mootdx.consts import HQ_HOSTS  # 官方主站列表：[(名称, ip, port), ...]
from mootdx.quotes import Quotes

# 社区补充 IP（2026-06 astock-skill 验证）：[(ip, port), ...]
COMMUNITY_IPS = [
    ('119.97.185.59', 7709), ('124.70.133.119', 7709), ('116.205.183.150', 7709),
    ('123.60.73.44', 7709), ('121.36.225.169', 7709), ('124.71.9.153', 7709),
]


def probe(ip: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except Exception:
        return False


def validate(client) -> bool:
    """真实取数验活：TCP 握手通过但取数为空 = 坏服务器。"""
    try:
        df = client.bars(symbol='600519', frequency=9, offset=5)
        return df is not None and not df.empty
    except Exception:
        return False


def try_server(ip: str, port: int, label: str) -> bool:
    if not probe(ip, port):
        print(f"  [TCP 不通] {label} {ip}:{port}")
        return False
    print(f"  [TCP 通]   {label} {ip}:{port}，取数验活…")
    try:
        client = Quotes.factory(market='std', server=(ip, port))
        if validate(client):
            df = client.bars(symbol='600519', frequency=9, offset=3)
            print(f"  [OK] 可用: {label} {ip}:{port} 贵州茅台日K {len(df)} 条")
            print(df[["datetime", "close"]].to_string(index=False))
            return True
        print(f"  [WARN] TCP 通但取数为空（坏服务器），跳过")
    except Exception as exc:  # noqa: BLE001
        print(f"  [WARN] {label} 取数异常: {exc}")
    return False


def main() -> None:
    print("== mootdx 通达信验证（官方主站优先）==")
    # 官方主站
    official = [(h[1], h[2], h[0]) for h in HQ_HOSTS]
    for ip, port, name in official:
        if try_server(ip, port, f"[官方]{name}"):
            return
    # 社区补充
    for ip, port in COMMUNITY_IPS:
        if try_server(ip, port, "[社区]"):
            return

    print("\n官方主站与社区 IP 全部取数为空。请按以下步骤处理：")
    print("  1) 运行官方测速：cd backend 后执行  python -m mootdx bestip")
    print("     （会真实测速挑出可用服务器并写入配置，可能需要 1-2 分钟）")
    print("  2) 测速完成后重新运行本脚本（config.json 已固化 BESTIP，直接生效）")
    print("  3) 若 bestip 也全部失败 → 说明当前网络封锁了通达信 7709 协议，该项搁置")

    # 顺带验证财务快照接口可用性
    try:
        client = Quotes.factory(market='std')
        fin = client.finance(symbol='600519')
        print("\n财务快照接口可调用（若上面无可用服务器则此结果仅证明接口存在）")
    except Exception as exc:  # noqa: BLE001
        print("财务快照不可用（可选功能，不影响 K 线）:", exc)


if __name__ == "__main__":
    main()

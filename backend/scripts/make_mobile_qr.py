"""生成固定二维码 PNG：手机微信扫码打开工具。

用法（IP 变化后重新执行）：
    python scripts/make_mobile_qr.py
默认生成 http://<本机局域网IP>:8765 的二维码到项目根目录 mobile_qr.png
可用 --url 指定固定地址（如已在路由器绑定固定 IP）：
    python scripts/make_mobile_qr.py --url http://192.168.0.100:8765
"""
import argparse
import socket
import sys
from pathlib import Path

import qrcode

ROOT = Path(__file__).resolve().parent.parent.parent  # stock-tool/


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:  # noqa: BLE001
        return "127.0.0.1"
    finally:
        s.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="生成手机访问二维码")
    parser.add_argument("--url", help="固定链接（如 http://192.168.0.100:8765）")
    parser.add_argument("--port", type=int, default=8765, help="端口（默认 8765）")
    parser.add_argument("--out", default=str(ROOT / "mobile_qr.png"), help="输出 PNG 路径")
    args = parser.parse_args()

    url = args.url or f"http://{lan_ip()}:{args.port}"
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=3)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out))
    print(f"OK: 二维码已生成 -> {out}")
    print(f"链接: {url}")
    print("用手机微信「扫一扫」即可打开工具。")


if __name__ == "__main__":
    sys.exit(main())

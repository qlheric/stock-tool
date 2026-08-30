"""手机访问二维码 API：生成可被微信扫码打开的链接二维码。"""
import io
import socket

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

router = APIRouter(prefix="/qr", tags=["qr"])


def _lan_ip() -> str:
    """探测本机局域网 IPv4 地址（UDP 连接外部 IP 不真正发包）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:  # noqa: BLE001
        return "127.0.0.1"
    finally:
        s.close()


@router.get("/lan-url")
def lan_url(port: int = 8765):
    """返回手机可访问的局域网地址（http://<LAN-IP>:<port>）。"""
    return {"code": 0, "msg": "ok", "data": {"url": f"http://{_lan_ip()}:{port}"}}


@router.get("/url")
def qr_url(text: str = Query(..., description="要编码的链接（如 http://192.168.0.100:8765）")):
    """生成二维码 PNG。text 必须是以 http:// 或 https:// 开头的链接，防止滥用。"""
    if not text.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="仅支持 http/https 链接")
    try:
        import qrcode

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=2,
        )
        qr.add_data(text)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return Response(
            content=buf.getvalue(),
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"二维码生成失败: {exc}") from exc

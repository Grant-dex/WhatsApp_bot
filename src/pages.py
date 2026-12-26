"""网页文件：更新程序后，浏览器一定会拿到新的脚本和样式。"""
import re
from pathlib import Path

from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

STATIC = Path(__file__).resolve().parent / "static"


# 只运行自己的脚本，只连自己的服务。万一有内容没转义，也变不成能执行的代码
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self'; media-src 'self'; connect-src 'self'; manifest-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")


def page(name: str) -> HTMLResponse:
    """给脚本和样式的地址加上文件时间。文件一变，地址就变，旧缓存自然失效。"""
    def versioned(m):
        try:
            return f"{m[1]}?v={(STATIC / m[1].lstrip('/')).stat().st_mtime_ns:x}{m[2]}"
        except OSError:
            return m[0]
    text = re.sub(r'(/assets/[\w.-]+\.(?:js|css))(")', versioned, (STATIC / name).read_text(encoding="utf-8"))
    return HTMLResponse(text, headers={"Cache-Control": "no-cache", "Content-Security-Policy": CSP})


class Assets(StaticFiles):
    """每次使用前先问一下有没有更新。没有变化时只回 304，不重复下载。"""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response

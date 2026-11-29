# -*- coding: utf-8 -*-
"""aitypeset 独立 HTTP 服务。"""
from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import state as _state
from .styles import HTML_NAME

_LOCK = threading.Lock()
_T: _state.Typesetter | None = None


def handle_act(action, ts: _state.Typesetter | None = None) -> dict:
    t = ts or _T
    if t is None:
        return {"ok": False, "error": "排版工作区未初始化"}
    with _LOCK:
        return t.apply(action)


def handle_get(path: str, ts: _state.Typesetter | None = None) -> tuple[int, str, bytes]:
    t = ts or _T
    if path.startswith("/health"):
        st = t.state if t else {}
        return 200, "application/json; charset=utf-8", json.dumps({
            "ok": True, "tool": "aitypeset", "style": st.get("style", "journal-cn"),
            "revision": st.get("revision", 0), "blocks": len(st.get("blocks") or []),
        }, ensure_ascii=False).encode("utf-8")
    if path.startswith("/state"):
        return 200, "application/json; charset=utf-8", json.dumps(
            t.state if t else {"ok": False}, ensure_ascii=False).encode("utf-8")
    if path.startswith("/catalog"):
        return 200, "application/json; charset=utf-8", json.dumps(
            _state.catalog(), ensure_ascii=False).encode("utf-8")
    if path.startswith("/"):
        if t is None:
            return 404, "text/plain; charset=utf-8", b"Not initialized"
        hp = t.root / HTML_NAME
        with _LOCK:
            if not hp.is_file() and t.state.get("blocks"):
                t.apply({"op": "render"})
        if hp.is_file():
            return 200, "text/html; charset=utf-8", hp.read_bytes()
        return 200, "text/html; charset=utf-8", b"<html><body><h3>aitypeset: empty</h3></body></html>"
    return 404, "text/plain; charset=utf-8", b"Not found"


def handle_post(path: str, obj: dict, ts: _state.Typesetter | None = None) -> tuple[int, dict]:
    if obj.get("__parse_error__"):
        return 400, {"ok": False, "error": "请求体不是合法 JSON"}
    if path.startswith("/act"):
        return 200, handle_act(obj, ts)
    if path.startswith("/fix"):
        return 200, handle_act({"op": "auto_fix", **obj}, ts)
    if path.startswith("/render"):
        return 200, handle_act({"op": "render"}, ts)
    if path.startswith("/export"):
        return 200, handle_act({"op": "export", **obj}, ts)
    return 404, {"ok": False, "error": f"未知接口：{path}"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _read_body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {"__parse_error__": True}

    def do_GET(self):
        code, ctype, body = handle_get(self.path)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        code, obj = handle_post(self.path, self._read_body())
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    global _T
    ap = argparse.ArgumentParser(description="AI 格式排版工作台 HTTP 服务")
    ap.add_argument("root", help="工作目录")
    ap.add_argument("--port", type=int, default=8797)
    args = ap.parse_args()
    _T = _state.Typesetter(Path(args.root).resolve())
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"aitypeset 服务 http://127.0.0.1:{args.port}/  root={_T.root}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

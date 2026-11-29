# -*- coding: utf-8 -*-
"""aiwriter 独立 HTTP 服务。"""
from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import state as _state
from .studio import HTML_NAME

_LOCK = threading.Lock()
_W: _state.Writer | None = None


def handle_act(action, w: _state.Writer | None = None) -> dict:
    wr = w or _W
    if wr is None:
        return {"ok": False, "error": "写作工作区未初始化"}
    with _LOCK:
        return wr.apply(action)


def handle_get(path: str, w: _state.Writer | None = None) -> tuple[int, str, bytes]:
    wr = w or _W
    if path.startswith("/health"):
        st = wr.state if wr else {}
        st_rep = _state.compute_status(st) if st else {}
        return 200, "application/json; charset=utf-8", json.dumps({
            "ok": True,
            "tool": "aiwriter",
            "mode": st.get("mode", "review"),
            "revision": st.get("revision", 0),
            "next_action": st_rep.get("next_action", "new"),
            "pool": len(st.get("pool") or []),
            "sections": len(st.get("sections") or {}),
        }, ensure_ascii=False).encode("utf-8")
    if path.startswith("/state"):
        return 200, "application/json; charset=utf-8", json.dumps(
            wr.state if wr else {"ok": False}, ensure_ascii=False).encode("utf-8")
    if path.startswith("/status"):
        st_rep = _state.compute_status(wr.state) if wr else {"ok": False}
        return 200, "application/json; charset=utf-8", json.dumps(
            st_rep, ensure_ascii=False).encode("utf-8")
    if path.startswith("/"):
        if wr is None:
            return 404, "text/plain; charset=utf-8", b"Not initialized"
        hp = wr.root / HTML_NAME
        with _LOCK:
            if not hp.is_file():
                wr.apply({"op": "render"})
        if hp.is_file():
            return 200, "text/html; charset=utf-8", hp.read_bytes()
        return 200, "text/html; charset=utf-8", b"<html><body><h3>aiwriter: empty</h3></body></html>"
    return 404, "text/plain; charset=utf-8", b"Not found"


def handle_post(path: str, obj: dict, w: _state.Writer | None = None) -> tuple[int, dict]:
    if obj.get("__parse_error__"):
        return 400, {"ok": False, "error": "请求体不是合法 JSON"}
    if path.startswith("/act"):
        return 200, handle_act(obj, w)
    if path.startswith("/verify"):
        return 200, handle_act({"op": "verify"}, w)
    if path.startswith("/compile"):
        return 200, handle_act({"op": "compile", **obj}, w)
    if path.startswith("/render"):
        return 200, handle_act({"op": "render"}, w)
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
    global _W
    ap = argparse.ArgumentParser(description="AI 全流程写作工作台 HTTP 服务")
    ap.add_argument("root", help="工作目录")
    ap.add_argument("--port", type=int, default=8798)
    args = ap.parse_args()
    _W = _state.Writer(Path(args.root).resolve())
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"aiwriter 服务 http://127.0.0.1:{args.port}/  root={_W.root}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

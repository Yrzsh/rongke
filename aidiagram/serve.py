# -*- coding: utf-8 -*-
"""AI 机制图独立 HTTP 服务 —— 让任何 Agent 或脚本通过本地 API 操作机制图。

    python -m aidiagram.serve <工作目录> --port 8796

    GET  /          交互式工作台（机制图.html）
    GET  /state     当前机制图状态 JSON（机制图.json）
    GET  /catalog   可用形状 / 25 种生物图元 / 8 种边语义 / pathway 图元目录
    GET  /patterns  SmartArt 机制图模板目录
    GET  /svg       当前渲染的 SVG
    GET  /health    服务状态
    POST /act       执行任意 aidiagram 动作（如 chain / apply_pattern / set_node / diagnose）
    POST /render    渲染 SVG + 更新工作台 HTML + 跑工艺审计与质量门
    POST /tune      自动评估方向/回边通道/宽度并择优落盘
"""
from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import patterns as _patterns
from . import state as _state
from . import studio as _studio

_LOCK = threading.Lock()
_D: _state.Diagram | None = None


def _json(handler, code: int, obj) -> None:
    body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def handle_act(action, diagram: _state.Diagram | None = None) -> dict:
    d = diagram or _D
    if d is None:
        return {"ok": False, "error": "机制图工作区未初始化"}
    with _LOCK:
        return d.apply(action)


def handle_get(path: str, diagram: _state.Diagram | None = None) -> tuple[int, str, bytes]:
    d = diagram or _D
    if path.startswith("/health"):
        st = d.state if d else {}
        body = json.dumps({
            "ok": True, "tool": "aidiagram",
            "mode": st.get("mode", "diagram"),
            "revision": st.get("revision", 0),
            "nodes": len(st.get("nodes") or []),
            "elements": len(st.get("elements") or []),
        }, ensure_ascii=False).encode("utf-8")
        return 200, "application/json; charset=utf-8", body
    if path.startswith("/state"):
        body = json.dumps(d.state if d else {"ok": False}, ensure_ascii=False).encode("utf-8")
        return 200, "application/json; charset=utf-8", body
    if path.startswith("/catalog"):
        body = json.dumps(_state.catalog(), ensure_ascii=False).encode("utf-8")
        return 200, "application/json; charset=utf-8", body
    if path.startswith("/patterns"):
        body = json.dumps({"patterns": _patterns.list_patterns()}, ensure_ascii=False).encode("utf-8")
        return 200, "application/json; charset=utf-8", body
    if path.startswith("/svg"):
        if d is None:
            return 404, "application/json; charset=utf-8", b'{"ok":false}'
        sp = d.root / _studio.SVG_NAME
        if not sp.is_file():
            with _LOCK:
                d.apply({"op": "render"})
        if sp.is_file():
            return 200, "image/svg+xml; charset=utf-8", sp.read_bytes()
        return 404, "application/json; charset=utf-8", json.dumps(
            {"ok": False, "error": "尚未出图"}, ensure_ascii=False).encode("utf-8")
    if path.startswith("/"):
        if d is None:
            return 404, "text/plain; charset=utf-8", b"Not initialized"
        hp = d.root / _studio.HTML_NAME
        with _LOCK:
            if not hp.is_file():
                if not _state.hard_gaps(d.state):
                    d.apply({"op": "render"})
                else:
                    _studio.render_html(d.state, d.root / _studio.SVG_NAME, hp)
        return 200, "text/html; charset=utf-8", hp.read_bytes()
    return 404, "text/plain; charset=utf-8", b"Not found"


def handle_post(path: str, obj: dict, diagram: _state.Diagram | None = None) -> tuple[int, dict]:
    if obj.get("__parse_error__"):
        return 400, {"ok": False, "error": "请求体不是合法 JSON"}
    if path.startswith("/act"):
        return 200, handle_act(obj, diagram)
    if path.startswith("/render"):
        return 200, handle_act({"op": "render"}, diagram)
    if path.startswith("/tune"):
        return 200, handle_act({"op": "tune", **obj}, diagram)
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
        _json(self, code, obj)


def main() -> int:
    global _D
    ap = argparse.ArgumentParser(description="AI 机制图工作台 HTTP 服务")
    ap.add_argument("root", help="工作目录")
    ap.add_argument("--port", type=int, default=8796)
    args = ap.parse_args()
    _D = _state.Diagram(Path(args.root).resolve())
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"aidiagram 服务 http://127.0.0.1:{args.port}/  root={_D.root}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""AI 画布接入层判据 —— 2026-11-10 深夜。

量的是「独立工具真的被 AI 够得着」，不是「又注册了两个名字」：
  · 常驻、不进预设、不改 SYSTEM、删 .py 自动退回；
  · 工具真调：空参数拿模板 → new_page → add → query → 越界负控 → move 修好
    → canvas_export 导出并读回；每次动作后台面窗口都刷新；
  · 后端拿不到时**明说能力不可用**，且 mount 不因此把预设判成 broken；
  · 围栏、失败不改状态、承重自检。
"""
from __future__ import annotations

import ast
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import rongke.caps as C                                       # noqa: E402
from rongke.caps import (always_on_capabilities, always_on_tool_names,  # noqa: E402
                         ensure_external_loaded, load_capability_preset,
                         reset_external_loader)
from rongke.tools import ToolRegistry                        # noqa: E402

ensure_external_loaded()
_cls = C._REGISTRY["@external/canvas-desk"]
V = sys.modules[_cls.__module__]

_fail = 0


def ok(m):
    print(f"[PASS] {m}")


def bad(m):
    global _fail
    _fail += 1
    print(f"[FAIL] {m}")


def eq(got, want, label):
    ok(label) if got == want else bad(f"{label}：期望 {want!r}，实际 {got!r}")


def truth(got, label):
    ok(label) if got else bad(label)


print("── 1. 常驻装载（挂载期绝不碰 aideck）──")
truth("@external/canvas-desk" in always_on_capabilities(), "常驻能力被自动发现")
truth(all(n in always_on_tool_names() for n in V.CanvasDesk.ESSENTIAL_TOOLS),
      "两个工具进常驻名单（单源）")
eq(set(V.CanvasDesk.ESSENTIAL_TOOLS),
   {n for n in always_on_tool_names() if n.startswith("canvas_")},
   "ESSENTIAL_TOOLS 与真注册名单一致（不是两处抄写）")
reg = ToolRegistry()
caps = load_capability_preset("baseline", ctx={"registry": reg})
eq(caps.healthy, True, "挂了新常驻能力后 baseline 仍 healthy")
eq(len(caps.report.results), 9, "baseline rows 不变（常驻不进预设报告）")
eq(caps.registered_tools, [], "常驻工具不进撤销清单（长命）")
for n in V.CanvasDesk.ESSENTIAL_TOOLS:
    truth(reg.get(n) is not None, f"工具已注册：{n}")

# ★ 承重：mount 里不许 import aideck —— 发行件没打包时会把**所有预设**判 broken
src = (ROOT / "rongke" / "caps_ext" / "canvas_desk.py").read_text(encoding="utf-8")
tree = ast.parse(src)
mount_fn = next((n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "mount"), None)
truth(mount_fn is not None, "找到 CanvasDesk.mount")
# ⚠️ 别用 `get_source_segment` + 字符串包含：注释里那句「不在这里 import aideck」
#    也会被扫进去（11-10 已踩过「扫源码连注释一起扫」的同型坑）。**用 AST 节点判**。
imports = [n for n in ast.walk(mount_fn) if isinstance(n, (ast.Import, ast.ImportFrom))]
truth(not imports, "★ mount 里没有任何 import（健康判据不被后端可用性绑架）")
truth("ALWAYS_ON = True" in src, "模块级常驻标记在场")

with tempfile.TemporaryDirectory(prefix="cdesk_empty_") as td:
    _orig = C.external_cap_dirs
    try:
        C.external_cap_dirs = lambda: [pathlib.Path(td)]
        reset_external_loader()
        eq("@external/canvas-desk" in always_on_capabilities(), False,
           "删掉 .py ⇒ 常驻能力自动退回")
        eq(always_on_tool_names(), [], "没有插件 ⇒ 没有常驻工具")
    finally:
        C.external_cap_dirs = _orig
        reset_external_loader()
truth("@external/canvas-desk" in always_on_capabilities(), "恢复目录后回来")

from rongke.contract import TaskContract                     # noqa: E402
from rongke.loop import SYSTEM, initial_messages             # noqa: E402
with tempfile.TemporaryDirectory(prefix="cdesk_sys_") as td:
    _c = TaskContract(raw_goal="x", needs_writing=False, acceptance=[],
                      deliverables=["x.pptx"], stages=[])
    eq(initial_messages(_c, topics_root=pathlib.Path(td), caps=caps)[0]["content"],
       SYSTEM, "SYSTEM 逐字节等价（常驻只落工具，不加段）")
eq([p.name for p in (ROOT / "rongke" / "presets").glob("*.json")
    if "canvas-desk" in p.read_text(encoding="utf-8")], [],
   "没有任何预设点名 canvas-desk（不加胶囊）")

print("\n── 2. 工具真调：AI 真的能摆弄图元 ──")
with tempfile.TemporaryDirectory(prefix="cdesk_tool_") as td:
    root = pathlib.Path(td)
    old = os.getcwd()
    try:
        os.chdir(root)
        r2 = ToolRegistry()
        load_capability_preset("baseline", ctx={"registry": r2})

        def act(obj):
            return json.loads(str(r2.call("canvas_act", {"action": json.dumps(
                obj, ensure_ascii=False)}).result))

        tpl = json.loads(str(r2.call("canvas_act", {}).result))
        eq(tpl.get("ok"), True, "零参数拿到动作模板")
        truth(all(k in tpl["actions"] for k in
                  ("new_page", "add", "query", "audit", "move")),
              "模板列出全部原子动作")
        eq(tpl.get("advisory"), True, "只给信息、不加门")

        p = act({"op": "new_page", "kind": "content", "title": "第一页"})
        eq(p.get("ok"), True, "new_page 真调通（空页不假红）")
        truth((root / "画布.html").is_file(), "★ 每次动作都刷新画布窗口")
        a = act({"op": "add", "type": "text", "box": [72, 36, 1136, 72],
                 "text": "AI 放进来的标题", "size": 40})
        eq(a.get("ok"), True, "add 真调通")
        eid = a["element"]["id"]
        eq(a.get("readback_equal"), True, "写后读回一致")
        truth("AI 放进来的标题" in (root / "画布.html").read_text(encoding="utf-8"),
              "人这边的窗口看得见刚放的图元")

        q = act({"op": "query"})
        truth(q["state"][0]["elements"][0]["id"] == eid,
              "★ query 报出当前 id，AI 不必靠上下文记状态")
        bad1 = act({"op": "add", "type": "text", "box": [9999, 0, 100, 50],
                    "text": "越界", "page": q["state"][0]["id"]})
        eq(bad1.get("ok"), False, "越界 ⇒ ok=False")
        eq(bad1.get("applied"), True, "但 applied=True（动作确实执行了）")
        truth(any(g["code"] == "OUT_OF_BOUNDS" for g in bad1["gaps"]),
              "缺口点名越界并给 move 动作")
        bid = bad1["element"]["id"]
        fixed = act({"op": "move", "eid": bid, "box": [72, 300, 400, 70]})
        eq(fixed.get("ok"), True, "只挪一个图元就修好")
        eq(act({"op": "audit"})["gaps"], [], "audit 干净")

        raw = (root / "画布.json").read_bytes()
        for label, obj in [("坏类型", {"op": "add", "type": "hologram", "box": [1, 2, 3, 4]}),
                           ("坏 id", {"op": "move", "eid": "nope", "box": [1, 2, 3, 4]}),
                           ("未知动作", {"op": "teleport"})]:
            rr = act(obj)
            truth(rr.get("ok") is False, f"负控：{label} ⇒ ok=False")
            eq((root / "画布.json").read_bytes(), raw,
               f"负控：{label} 后盘上状态一字不动")

        ex = json.loads(str(r2.call("canvas_export", {}).result))
        eq(ex.get("ok"), True, f"canvas_export 真导出（missing={ex.get('readback_missing')}）")
        eq(ex.get("slides"), 1, "导出页数与画布一致")
        eq(ex.get("readback_missing"), [], "★ 文字逐行读回零缺失")
        truth((root / "deck.pptx").stat().st_size > 10000, "盘上真有 .pptx")

        fence = json.loads(str(r2.call("canvas_act", {
            "action": '{"op":"query"}', "root": "../escape"}).result))
        eq(fence.get("ok"), False, "负控：root 越出工作区被拒")
    finally:
        os.chdir(old)

print("\n── 3. 后端不可用：明说，不静默降级 ──")


def current_mod():
    """⚠️ 第 1 节的 `reset_external_loader()` 会**重新 exec** 外部模块，
    缓存的 `V` 会指向旧那份 ⇒ 打桩落不到工具闭包上。每次都从注册表取回
    **当前**加载的模块（11-10 readiness 那次同型坑）。"""
    cls = C._REGISTRY["@external/canvas-desk"]
    return sys.modules[cls.__module__]


V3 = current_mod()
_orig_load = V3._load_aideck
try:
    V3._load_aideck = lambda: None
    r3 = ToolRegistry()
    eq(load_capability_preset("baseline", ctx={"registry": r3}).healthy, True,
       "★ 后端不在场，挂载仍 healthy（不绑架预设健康）")
    rep = json.loads(str(r3.call("canvas_act", {"action": '{"op":"query"}'}).result))
    truth(rep.get("ok") is False
          and "CANVAS_BACKEND_UNAVAILABLE" in str(rep.get("error")),
          "★ 工具回包明说能力不可用（不是空报告 / 不假装成功）")
    rep2 = json.loads(str(r3.call("canvas_export", {}).result))
    truth("CANVAS_BACKEND_UNAVAILABLE" in str(rep2.get("error")),
          "导出同样明说，不静默降级")
finally:
    V3._load_aideck = _orig_load

print("\n── 4. 承重自检 ──")
V4 = current_mod()
_orig_next = V4._next_for
try:
    V4._next_for = lambda op, rep: ""
    with tempfile.TemporaryDirectory(prefix="cdesk_bear_") as td:
        old = os.getcwd()
        try:
            os.chdir(td)
            r4 = ToolRegistry()
            load_capability_preset("baseline", ctx={"registry": r4})
            rep = json.loads(str(r4.call("canvas_act", {"action": '{"op":"new_page"}'}).result))
            eq(rep.get("next"), "", "短路 next ⇒ 回包失去下一步动作（判据在承重）")
        finally:
            os.chdir(old)
finally:
    V4._next_for = _orig_next

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] AI 画布接入层判据全部通过")

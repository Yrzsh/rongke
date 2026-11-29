# -*- coding: utf-8 -*-
"""荣珂 子代理派发失败 接线自测（2026-11-14 新建）。

守的是一条：子代理**派发这一步失败**不许伪装成 `ToolCall.ok=True`。
旧 `delegate` 把两类失败都**拼成字符串返回**，而 `ToolRegistry.call`
（tools.py:403-421）只在 `fn` 抛异常时置 `ok=False` ⇒ 派发失败、
`SubagentResult(ok=False)` 全被记成 `ok=True`，假证据进证据门/统计。

判据一律走**真注册表** `registry.call("subagent", ...)`，而不是直接调
`delegate` —— 必须证明经过内核那条路 `ok` 确实是 False。

零依赖：三条派发分支都在 `run()` 前部短路、**不起子内核**；cfg 用手搭的
`SimpleNamespace`，绕开 `Config.load()`；只用标准库 + rongke 三个模块。
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke.subagent import SubagentResult, SubagentRunner   # noqa: E402
from rongke.tools import Tool, ToolRegistry          # noqa: E402

ok_all = True


def check(label, got, want):
    global ok_all
    good = got == want
    ok_all = ok_all and good
    print(f"  [{'PASS' if good else 'FAIL'}] {label}")
    if not good:
        print(f"         期望 {want!r}，实际 {got!r}")


def check_true(label, cond, extra=""):
    check(label + (f"  {extra}" if extra and not cond else ""), bool(cond), True)


def make_runner(enabled: bool = True) -> SubagentRunner:
    """手搭 cfg，绕开 `Config.load()`（零依赖、不起真配置）。"""
    cfg = SimpleNamespace(subagent=SimpleNamespace(
        enabled=enabled, max_turns=12, max_concurrent=1,
        # `_make_workspace` 只在成功路径才用；三条派发分支短路在前，碰不到它。
        runtime=SimpleNamespace(workspace_dir=".")))
    return SubagentRunner(cfg=cfg)


def registry_with(fn) -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(Tool(name="subagent", description="把任务派给隔离子代理",
                      parameters={"type": "object", "properties": {}},
                      fn=fn, source="core"))
    return reg


def _boom(*a, **k):
    raise RuntimeError("派发时炸了：transport down")


print("═" * 74)
print("荣珂 子代理派发失败接线自测")
print("═" * 74)

# ─────────────────────────────── 1. 第一类失败：run() 抛异常
print("\n═══ 1. run() 抛异常（替身）⇒ ToolCall.ok=False ═══")
r1 = make_runner()
r1.run = _boom
tc1 = registry_with(r1.delegate).call("subagent", {"task": "查点东西"})
check("run 抛异常 ⇒ ToolCall.ok=False", tc1.ok, False)
check_true("error 带上了异常原因", "transport down" in tc1.error, tc1.error[:200])
check_true("error 点名是 SubagentDispatchError（专用异常而非通用错）",
           "SubagentDispatchError" in tc1.error, tc1.error[:200])
check_true("error 明确劝阻重复同一个调用",
           "不要重复同一个调用" in tc1.error, tc1.error[:200])

# ─────────────────────────────── 2. 第二类失败：ok=False 三条派发分支
print("\n═══ 2. SubagentResult(ok=False) 三条派发分支 ⇒ ok=False ═══")
r2 = make_runner()
tc2 = registry_with(r2.delegate).call(
    "subagent", {"task": "任务", "profile": "__绝对不存在的profile__"})
check("profile 不存在 ⇒ ToolCall.ok=False", tc2.ok, False)
check_true("error 含原因（没有这个子代理 profile）",
           "profile" in tc2.error and "没有这个" in tc2.error, tc2.error[:200])

r3 = make_runner()
r3.enabled = False
tc3 = registry_with(r3.delegate).call("subagent", {"task": "任务"})
check("enabled=false ⇒ ToolCall.ok=False", tc3.ok, False)
check_true("error 含原因（enabled=false）", "enabled" in tc3.error, tc3.error[:200])

r4 = make_runner()
tc4 = registry_with(r4.delegate).call("subagent", {"task": ""})
check("task 空 ⇒ ToolCall.ok=False", tc4.ok, False)
check_true("error 含原因（task 是空的）",
           "task" in tc4.error and "空" in tc4.error, tc4.error[:200])

# ─────────────────────────────── 3. 成功路径不变
print("\n═══ 3. 成功路径仍 ok=True、error 为空 ═══")
r5 = make_runner()
r5.run = lambda *a, **k: SubagentResult(
    profile="coder", ok=True, final="这是子代理交回的结论", max_turns=12)
tc5 = registry_with(r5.delegate).call("subagent", {"task": "任务"})
check("成功 ⇒ ToolCall.ok=True", tc5.ok, True)
check("成功 ⇒ error 为空串", tc5.error, "")
check_true("成功 ⇒ result 里带着交回的结论",
           "这是子代理交回的结论" in tc5.result, tc5.result[:200])

# ─────────────────────────────── 4. 负控：失败绝不能被误记为成功
print("\n═══ 4. 负控：失败不会被误记为成功（回包形状承重）═══")
r6 = make_runner()
r6.run = _boom
_raised, _etype, _emsg = False, "（没抛）", ""
try:
    _out = r6.delegate("任务")
    _etype = f"（没抛，返回了 {type(_out).__name__}）"
except Exception as e:        # 不 import 专用异常类：改前负控也要能跑起来逐条打红
    _raised, _etype, _emsg = True, type(e).__name__, str(e)
check_true("delegate 对失败抛 SubagentDispatchError（不是返回文本）",
           _raised and _etype == "SubagentDispatchError", _etype)
check_true("旧口径『子代理没能起来 / 这不是任务失败』提示全文仍在",
           "子代理没能起来" in _emsg and "这不是任务失败" in _emsg, _emsg[:200])
check_true("并补了『不要重复同一个调用』",
           "不要重复同一个调用" in _emsg, _emsg[:200])

# 承重自检：把「抛异常」换成「返回失败文本」，同一注册表立刻又记成 ok=True
tc_live = registry_with(r6.delegate).call("subagent", {"task": "任务"})
tc_dead = registry_with(
    lambda task, profile="": "⛔ 伪装成文本的失败").call(
        "subagent", {"task": "任务"})
check("承重：机制在位（抛异常）⇒ ok=False", tc_live.ok, False)
check("承重：换成返回文本 ⇒ 又滑成 ok=True（证明抛异常在承重）",
      tc_dead.ok, True)

print("\n" + "═" * 74)
print("全部通过 ✅" if ok_all else "有失败 ❌")
print("═" * 74)
sys.exit(0 if ok_all else 1)

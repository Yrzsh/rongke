# -*- coding: utf-8 -*-
"""AI-Facing Tools & Desks SDK 回归判据（`tool_sdk.py` / `state_store.py` / `tools.py` / `pathway.py` / `catalogs.py`）。

覆盖六个方向的**正控 + 负控**：
  1. `ToolResult`（`success` / `fail`）经 `ToolRegistry.call()` 原生解包（`ok` / `error` / 失败不抽锚点）与 `ToolRegistry.retain()`；
  2. `ActionRouter` 动作注册、单源 `guide()`、非法 JSON / 缺 `op` / 未知 `op` / 异常拦截；
  3. `safe_workspace_path` 路径围栏（阻断 `../` 越界与同前缀兄弟目录绕过）；
  4. `JsonStateStore`（原子写回、乐观锁 `REVISION_CONFLICT`、`transaction()` 原子提交与异常回滚至 `.tx.last.json` 零删除调用）与 `EventLogStore`（`retract` `seq -> target_seq` 守卫、防伪造 `seq`、尾行读回校验）；
  5. `apply_schema_budget()` 优先级分层（18,000 字符紧预算下保住 `read_file` / `write_file`，不被重型工作台字母序饿死）；
  6. `pathway.Scene.apply` `set_element` 校验与原子回滚 + `catalogs.verify_current()` 分项枚举（`svgdiagram` / `typeset`）读回与漂移检测。
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import caps                                       # noqa: E402
from rongke import catalogs as K                              # noqa: E402
from rongke import manuscript as M                            # noqa: E402
from rongke import pathway as PW                              # noqa: E402
from rongke import svgdiagram as SD                           # noqa: E402
from rongke import typeset as TS                              # noqa: E402
from rongke import visual_layout as VL                        # noqa: E402
from rongke.state_store import (                              # noqa: E402
    EventLogStore,
    JsonStateStore,
    atomic_write_text,
)
from rongke.tool_sdk import (                                 # noqa: E402
    ActionRouter,
    DESK_TOOL_PRIORITY,
    DeskCapability,
    ToolResult,
    register_tool_specs,
    safe_workspace_path,
)
from rongke.tools import (                                    # noqa: E402
    ESSENTIAL_TOOLS,
    Tool,
    ToolRegistry,
    apply_schema_budget,
    schema_chars,
)

_fail = 0


def ok(msg: str) -> None:
    print(f"  [PASS] {msg}")


def bad(msg: str) -> None:
    global _fail
    _fail += 1
    print(f"  [FAIL] {msg}")


def eq(got, want, label: str) -> None:
    if got == want:
        ok(label)
    else:
        bad(f"{label}：期望 {want!r}，实得 {got!r}")


def truth(cond, label: str) -> None:
    if cond:
        ok(label)
    else:
        bad(label)


# ══════════════════ 1. ToolResult & ToolRegistry.call / retain ══════════════════
print("\n── 1. ToolResult 原生解包与 ToolRegistry.retain ──")
reg = ToolRegistry()
reg.register(Tool(
    name="sdk_ok",
    description="返回成功 ToolResult",
    parameters={"type": "object", "properties": {"n": {"type": "integer"}}, "required": []},
    fn=lambda n=7: ToolResult.success(
        {"count": n, "doi": "10.1038/s41586-021-03456-7"},
        applied=True,
        advisory=True,
        next="下一步调 verify",
        custom_top="top_val",
    ),
))
reg.register(Tool(
    name="sdk_fail",
    description="返回失败 ToolResult（含假 DOI 测试锚点屏蔽）",
    parameters={"type": "object", "properties": {}, "required": []},
    fn=lambda: ToolResult.fail(
        "配置校验未过",
        applied=False,
        gaps=[{"code": "BAD_CFG", "level": "hard"}],
        next="修正配置后重调",
        leaked_doi="10.1038/s41586-021-99999-9",
    ),
))
reg.register(Tool(
    name="legacy_str",
    description="存量字符串工具",
    parameters={"type": "object", "properties": {}, "required": []},
    fn=lambda: "plain_result",
))

tc_ok = reg.call("sdk_ok", {"n": 42})
eq(tc_ok.ok, True, "ToolResult.success ⇒ ToolCall.ok=True")
eq(tc_ok.error, "", "ToolResult.success ⇒ ToolCall.error 为空")
body_ok = json.loads(tc_ok.result)
eq((body_ok["ok"], body_ok["applied"], body_ok["advisory"], body_ok["data"]["count"], body_ok["custom_top"]),
   (True, True, True, 42, "top_val"),
   "ToolResult.to_json 完整保留 data / applied / advisory / extra 字段")
eq(tc_ok.to_dict()["anchors"].get("doi"), ["10.1038/s41586-021-03456-7"],
   "成功 ToolResult 的锚点正常抽取")

tc_fail = reg.call("sdk_fail", {})
eq(tc_fail.ok, False, "★ 负控：ToolResult.fail ⇒ ToolCall.ok=False（不再伪装成 ok=True 字符串）")
eq(tc_fail.error, "配置校验未过", "★ 负控：ToolResult.fail 的 error 同步进 ToolCall.error")
body_fail = json.loads(tc_fail.result)
eq((body_fail["ok"], body_fail["applied"], body_fail["gaps"][0]["code"]),
   (False, False, "BAD_CFG"),
   "失败 ToolResult 仍保留结构化 JSON 载荷（gaps / next 可读）")
eq(tc_fail.to_dict()["anchors"], {},
   "★ 负控：ToolResult.fail 按失败调用处理，绝不抽取假证据锚点")

tc_str = reg.call("legacy_str", {})
eq((tc_str.ok, tc_str.result), (True, "plain_result"), "存量 str 返回值 100% 兼容")

removed = reg.retain(["sdk_ok"])
eq(removed, ["legacy_str", "sdk_fail"], "ToolRegistry.retain 返回被移除的有序工具名")
eq(reg.names(), ["sdk_ok"], "ToolRegistry.retain 精确只留白名单工具")


# ══════════════════ 2. ActionRouter ══════════════════
print("\n── 2. ActionRouter 声明式动作路由与单源 guide ──")
router = ActionRouter(name="demo_desk", guide_header="【演示台动作手册】")


@router.op("inspect", mutating=False, doc="只读查看当前对象")
def _op_inspect(payload: dict, scale: int = 1) -> ToolResult:
    return ToolResult.success({"id": payload.get("id", "root"), "scale": scale}, applied=False)


@router.op("mutate", mutating=True, doc="修改节点属性")
def _op_mutate(payload: dict, scale: int = 1) -> ToolResult:
    if payload.get("explode"):
        raise ValueError("非法参数值")
    return ToolResult.success({"updated": payload.get("id"), "scale": scale}, applied=True)


eq(router.ops(), ("inspect", "mutate"), "router.ops() 保序返回全部注册动作")
eq(router.mutating_ops(), ("mutate",), "router.mutating_ops() 精确区分写动作")
eq((router.is_mutating("inspect"), router.is_mutating("mutate"), router.is_mutating("nope")),
   (False, True, False), "router.is_mutating() 正负控")
guide_txt = router.guide()
truth("【演示台动作手册】" in guide_txt and "inspect [读]" in guide_txt and "mutate [写]" in guide_txt,
      "router.guide() 从同一份注册表生成动作说明")

r_ok = router.dispatch('{"op": "inspect", "id": "n1"}', scale=3)
eq((r_ok.ok, r_ok.data), (True, {"id": "n1", "scale": 3}), "JSON 字符串 action 正常路由并透传上下文")
r_bad_json = router.dispatch("{bad json")
eq((r_bad_json.ok, "不是合法 JSON" in r_bad_json.error), (False, True), "负控：坏 JSON 被拦截")
r_no_op = router.dispatch({"id": "n1"})
eq((r_no_op.ok, "缺少 op" in r_no_op.error), (False, True), "负控：缺 op 字段被拦截")
r_unk = router.dispatch({"op": "drop_all"})
eq((r_unk.ok, "未知 op" in r_unk.error and "inspect" in r_unk.next), (False, True),
   "负控：未知 op 被拦截且 next 列出合法动作")
r_exc = router.dispatch({"op": "mutate", "explode": True}, catch_errors=True)
eq((r_exc.ok, "ValueError: 非法参数值" in r_exc.error), (False, True),
   "负控：catch_errors=True 将异常包装为结构化 ToolResult.fail")


# ══════════════════ 3. safe_workspace_path 围栏 ══════════════════
print("\n── 3. safe_workspace_path 路径围栏（防 ../ 与同前缀兄弟目录绕过）──")
with tempfile.TemporaryDirectory(prefix="sdk_path_") as td:
    base = Path(td) / "ws"
    sibling = Path(td) / "ws_evil"
    base.mkdir()
    sibling.mkdir()

    p1 = safe_workspace_path("sub/a.svg", base)
    eq(p1, (base / "sub" / "a.svg").resolve(), "工作区内相对路径放行")
    p2 = safe_workspace_path(base / "b.md", base)
    eq(p2, (base / "b.md").resolve(), "工作区内绝对路径放行")

    for label, raw, allow_abs in [
        ("空路径", "   ", False),
        ("上级逃逸 ../", "../secret.txt", False),
        ("深层相对逃逸", "sub/../../secret.txt", True),
        ("同前缀兄弟目录（startswith 漏洞形状）", "../ws_evil/pwn.txt", True),
        ("界外绝对路径（默认严格模式）", str(sibling / "pwn.txt"), False),
    ]:
        blocked = False
        try:
            safe_workspace_path(raw, base, allow_abs=allow_abs)
        except ValueError:
            blocked = True
        truth(blocked, f"★ 负控拦截：{label} ({raw!r})")

    p_abs_ok = safe_workspace_path(sibling / "ext.svg", base, allow_abs=True)
    eq(p_abs_ok, (sibling / "ext.svg").resolve(),
       "allow_abs=True 仅放行显式绝对路径（供单测临时目录直调），相对 ../ 仍严拦")


# ══════════════════ 4. JsonStateStore & EventLogStore ══════════════════
print("\n── 4. JsonStateStore 事务/乐观锁/快照 与 EventLogStore 台账守卫 ──")
with tempfile.TemporaryDirectory(prefix="sdk_store_") as td:
    root = Path(td)
    wrep = atomic_write_text(root / "atomic.txt", "第一行\n第二行\n")
    eq((wrep["ok"], wrep["readback_equal"], (root / "atomic.txt").read_bytes()),
       (True, True, "第一行\n第二行\n".encode("utf-8")),
       "atomic_write_text 写后读回一致且落盘纯 LF")

    store = JsonStateStore(
        root / "场景.json",
        empty_factory=lambda: {"schema_version": 1, "revision": 0, "nodes": [], "checkpoints": []},
    )
    st0, status0 = store.load()
    eq((status0, st0["revision"]), ("absent", 0), "文件不存在时返回 absent 与空初态")

    tx1 = store.transaction(lambda s: dict(s, revision=1, nodes=["A", "B"]))
    eq((tx1["ok"], tx1["applied"], tx1["readback_equal"], tx1["revision"]),
       (True, True, True, 1), "transaction 首次原子提交并读回")

    tx_conf = store.transaction(lambda s: dict(s, revision=2, nodes=["C"]), expected_revision=99)
    eq((tx_conf["ok"], tx_conf["applied"], tx_conf.get("code"), tx_conf.get("current_revision")),
       (False, False, "REVISION_CONFLICT", 1),
       "★ 负控：expected_revision 不符 ⇒ REVISION_CONFLICT 且盘上状态不动")

    raw_before = (root / "场景.json").read_bytes()
    tx_err = store.transaction(lambda _s: (_ for _ in ()).throw(RuntimeError("中途失败")))
    eq((tx_err["ok"], tx_err["applied"], (root / "场景.json").read_bytes() == raw_before),
       (False, False, True),
       "★ 负控：事务回调抛错 ⇒ 目标文件一个字节不动")

    cur, _ = store.load()
    cp = store.snapshot(cur, label="初版")
    cur["nodes"].append("C")
    cur["revision"] = 2
    store.save(cur)
    restored = store.restore(store.load()[0], "初版")
    eq((restored is not None, restored["nodes"], restored["revision"]),
       (True, ["A", "B"], 3),
       "snapshot + restore 按标签恢复历史快照并递增 revision")

    # 坏 JSON 不许静默当空
    (root / "坏状态.json").write_text("{broken", encoding="utf-8")
    _, bad_st = JsonStateStore(root / "坏状态.json").load()
    truth(bad_st.startswith("error:"), f"★ 负控：损坏状态文件返回 {bad_st}，不静默当空")

    # EventLogStore
    elog = EventLogStore(root / "台账.jsonl")
    e1 = elog.append("measure", {"metric": "yield", "val": 47.3, "seq": 999})
    eq((e1["ok"], e1["verified"], e1["seq"]), (True, True, 1),
       "EventLogStore 首条追加成功，且忽略调用方伪造的 seq=999")
    e2 = elog.append("retract", {"seq": 1, "why": "录入笔误"})
    eq((e2["ok"], e2["seq"], e2["record"].get("target_seq")), (True, 2, 1),
       "★ EventLogStore 防 seq 覆盖守卫：retract 误传的 seq=1 自动迁入 target_seq")
    eq(elog.dead_seqs(), {1}, "dead_seqs() 准确识别已作废事件序号")

    e_blocked = elog.append(
        "measure",
        {"metric": "bad"},
        validator=lambda rec, _evs: "缺少数值 val" if "val" not in rec else None,
    )
    eq((e_blocked["ok"], e_blocked["applied"], len(elog.events())),
       (False, False, 2),
       "★ 负控：validator 拒收时绝不写入 JSONL 台账")


# ══════════════════ 5. apply_schema_budget 优先级与防饥饿 ══════════════════
print("\n── 5. apply_schema_budget 优先级分层（防字母序饿死 read_file / write_file）──")
r_budget = ToolRegistry()
caps.load_capability_preset("baseline", ctx={"registry": r_budget})
for n in ("read_file", "write_file", "edit_file", "deliver_task", "report_blocker", "load_skill", "subagent"):
    if r_budget.get(n) is None:
        r_budget.register(Tool(
            name=n,
            description=f"核心基元 {n}",
            parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
            fn=lambda **k: "ok",
        ))
all_schemas = r_budget.openai_schemas()
always_names = caps.always_on_tool_names()
eq(len(always_names), 15, "常驻工作台收敛为 15 个正交工具")
always_total = schema_chars([r_budget.get(n).openai_schema() for n in always_names])
truth(always_total < 12000, f"15 个常驻工具 Schema 消肿后仅 {always_total} chars（原 22,536 chars）")

kept_18k, _ = apply_schema_budget(all_schemas, 18000)
kept_18k_names = {s["function"]["name"] for s in kept_18k}
truth({"read_file", "write_file", "edit_file", "subagent", "paper_studio",
       "deliver_task", "report_blocker", "load_skill"} <= kept_18k_names,
      "★ 18,000 字符紧预算（strict-v2 口径）下 read_file / write_file / edit_file / subagent / paper_studio 全部保住")

# 极端紧预算（3,500 chars）：重型工作台（priority=80）先被裁，read_file/write_file（priority=10）依然在场
kept_3k, dropped_3k = apply_schema_budget(all_schemas, 3500)
kept_3k_names = {s["function"]["name"] for s in kept_3k}
truth("read_file" in kept_3k_names and "write_file" in kept_3k_names,
      "★ 3,500 字符极紧预算下 read_file / write_file 仍优先于 canvas_*/deck_*/diagram_svg 保留")
truth("diagram_svg" in dropped_3k and "typeset" in dropped_3k,
      "重型常驻工作台在极紧预算下先让位（调用时走 scope_fallback 按需展开）")


# ══════════════════ 6. pathway 事务校验 & catalogs 分项读回 & 下沉模块直连 ══════════════════
print("\n── 6. pathway.set_element 校验回滚 / catalogs 分项对账 / 纯领域模块直连 ──")
sc = PW.Scene("通路事务测试")
sc.apply({"op": "new", "panels": [{"id": "cell", "label": "胞内"}]})
r_add = sc.apply({"op": "add_element", "id": "p1", "panel": "cell", "kind": "protein", "label": "AKT", "at": [0.3, 0.4]})
eq(r_add["ok"], True, "pathway.Scene 正常添加 protein 图元")
r_bad_set = sc.apply({"op": "set_element", "id": "p1", "kind": "non_existent_glyph"})
eq(r_bad_set["ok"], False, "★ 负控：set_element 改成非法图元 kind ⇒ validate 拦截并回 ok=False")
eq((sc.state["elements"][0]["kind"], sc.state["revision"]), ("protein", 2),
   "★ 负控：set_element 失败后图元属性与 revision 整笔回滚，不留半截脏状态")
r_bad_pos = sc.apply({"op": "set_element", "id": "p1", "at": [5.0, -2.0]})
eq((r_bad_pos["ok"], sc.state["elements"][0]["at"]), (False, [0.3, 0.4]),
   "★ 负控：set_element 改成越界坐标 ⇒ 整笔回滚")
r_good_set = sc.apply({"op": "set_element", "id": "p1", "label": "p-AKT"})
eq((r_good_set["ok"], sc.state["elements"][0]["label"], sc.state["revision"]),
   (True, "p-AKT", 3), "合法的 set_element 通过 validate 并递增 revision")

# catalogs.verify_current 分项枚举
eq(K.verify_current("svgdiagram", SD.NODE_KINDS, field="nodes")["ok"], True,
   "catalogs.verify_current('svgdiagram', field='nodes') 读回通过")
eq(K.verify_current("svgdiagram", SD.EDGE_KINDS, field="edges")["ok"], True,
   "catalogs.verify_current('svgdiagram', field='edges') 读回通过")
eq(K.verify_current("svgdiagram", {"nodes": SD.NODE_KINDS, "edges": SD.EDGE_KINDS})["ok"], True,
   "catalogs.verify_current('svgdiagram', {'nodes':..., 'edges':...}) 整表读回通过")
eq(K.verify_current("typeset", {"styles": tuple(TS.STYLES), "roles": TS.ROLES})["ok"], True,
   "catalogs.verify_current('typeset', {'styles':..., 'roles':...}) 整表读回通过")
drift_rep = K.verify_current("svgdiagram", {"nodes": ("process",), "edges": SD.EDGE_KINDS})
eq((drift_rep["ok"], len(drift_rep["drift"]) > 0), (False, True),
   "★ 负控：分项枚举缺失时 verify_current 当场报红并列出 drift")

# 纯领域模块 manuscript / visual_layout 直连
chk_rep = M.check("# 标题\n\n摘要：好。\n\n关键词：甲；乙\n\n## 引言\n正文[1]。\n\n## 参考文献\n[1] 张三. 文[J]. 刊, 2020.\n")
eq(chk_rep["hard"], 0, "rongke.manuscript.check 纯模块直调零硬问题")
vis_rep = VL.scan_visuals("# 标题\n\n## 1 引言\n见表 1。\n\n表 1　对照\n|a|b|\n|---|---|\n|1|2|\n\n## 参考文献\n[1] x\n")
eq((vis_rep["ok"], vis_rep["counts"]["tables"]), (True, 1),
   "rongke.visual_layout.scan_visuals 纯模块直调通过")

print()
if _fail:
    print(f"[FAIL] tool_sdk_test 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] AI-Facing Tools & Desks SDK 判据全部通过")

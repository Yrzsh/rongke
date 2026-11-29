# -*- coding: utf-8 -*-
"""AI 操作面协议判据 —— 「如臂指使」不是形容词，是可判定的契约。

起因（2026-11-12 晚）：用户指出「机制图做的还是不行」，并要求去 GitHub
找项目优化「AI 的脚手架」。读完 286486/kalamo 的 MCP 接口模式调研、
yashagw/excalidraw-boards/docs/mcp.md、QuekenouLn/excalidraw-mcp、
tldraw Agent Starter Kit 后，把四条原则落成判据：

  ① 显式回执 —— 每次写回 affected ids / field diff / revision / summary；
  ② 分层读取 —— describe（摘要）/ inspect（选区）/ query（全量）；
  ③ 意图级事务 —— 一条指令改一批，一次 revision，失败整笔不落盘；
  ④ 双通道反馈 —— 结构化状态 + 可读 SVG + 写后自检，缺件如实说明。

外加乐观锁（Excalidraw 的 expectedRevision）、快照/回滚（撤销分组），
以及「协议升级不能破坏默认路径 / 工具数 / 门数」的负控。
"""
from __future__ import annotations

import ast
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import diagram_state as S                        # noqa: E402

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


with tempfile.TemporaryDirectory(prefix="rk_surface_") as _td:
    TD = pathlib.Path(_td)
    P = TD / "机制图.json"

    def run(a):
        return S.apply(a, P)

    def disk():
        return json.loads(P.read_text("utf-8"))

    # ══ A 显式回执 ════════════════════════════════════════════
    print("\n── A 写操作必须给回执 ──")
    run({"op": "new", "title": "通路"})
    run({"op": "add_node", "id": "a", "label": "配体"})
    run({"op": "add_node", "id": "b", "label": "受体"})
    r = run({"op": "set_node", "id": "b", "label": "TβRI 受体"})
    truth(all(k in r for k in ("affected", "diff", "revision", "summary", "next")),
          "A1 写回包带 affected/diff/revision/summary/next（Figma use_figma 口径）")
    eq(r["affected"]["nodes"], ["b"],
       "A2 affected 只点名被改的那个 id（不是整份状态）")
    eq([d for d in r["diff"] if d.get("field") == "label"],
       [{"type": "nodes", "id": "b", "field": "label",
         "before": "受体", "after": "TβRI 受体"}],
       "A3 diff 是逐字段 before→after（不是字符串包含）")
    truth("TβRI 受体" in r["summary"] or "通路" in r["summary"],
          "A4 summary 是语义可读的一句话，不是裸 UUID / 整份 JSON")
    r2 = run({"op": "set_node", "id": "ghost", "label": "X"})
    eq(r2["ok"], False, "A5 负控 改不存在的 id ⇒ 失败")
    truth("affected" not in r2, "A5b 失败回包不发假回执")
    eq(disk()["revision"], r["revision"],
       "A6 失败动作没改盘上 revision")

    # ══ B 乐观锁 ═════════════════════════════════════════════√
    print("\n── B 过期回执不能覆盖别人的改动 ──")
    cur = disk()["revision"]
    good = run({"op": "set_node", "id": "a", "label": "TGF-β 配体",
                "expected_revision": cur})
    eq(good["ok"], True, "B1 带正确 revision ⇒ 通过")
    stale = run({"op": "set_node", "id": "a", "label": "不该生效",
                 "expected_revision": cur - 1})
    eq(stale["ok"], False, "B2 ★ 过期 revision ⇒ REVISION_CONFLICT")
    truth("REVISION_CONFLICT" in stale.get("error", ""),
          "B2b 错误码可读，不是裸异常")
    eq(stale.get("current_revision"), cur + 1,
       "B2c 回包给出当前 revision，AI 能直接纠正")
    eq(disk()["nodes"][0]["label"], "TGF-β 配体",
       "B2d 盘上没被过期动作覆盖")
    eq(run({"op": "set_node", "id": "a", "label": "配体2"})["ok"], True,
       "B3 不带 expected_revision 仍兼容（协议升级不破旧调用）")

    # ══ C 分层读取 / 按需披露 ═════════════════════════════════
    print("\n── C 分层读取 ──")
    g = run({"op": "guide"})
    eq(set(g["ops"]), set(S.OPS),
       "C1 guide 的 ops 与单源 OPS 完全一致（渐进式披露）")
    truth(all(op in g["guide"] for op in S.COMPOUND_OPS),
          "C2 guide 把意图级 op 也讲清楚")
    d = run({"op": "describe"})
    truth(len(d["summary"]) < len(d["detail"]),
          "C3 describe 的 concise 比 detailed 短（真的分层，不是同一份）")
    truth("rev" in d["summary"] and "节点" in d["summary"],
          "C4 摘要语义可读（含版本与结构，不是 UUID 列表）")
    i = run({"op": "inspect", "ids": ["a", "不存在"]})
    eq({e["id"] for e in i["elements"]}, {"a"},
       "C5 inspect 只回选中的元素")
    eq(i["missing"], ["不存在"], "C5b 不存在的 id 被点名，不静默丢")
    q = run({"op": "query"})
    qd = run({"op": "query", "response_format": "detailed"})
    truth(len(qd["summary"]) > len(q["summary"]),
          "C6 response_format=detailed 让摘要展开（token 控制权交给 AI）")
    eq(set(q["scene"]), {"summary", "node_ids", "edge_ids",
                         "group_ids", "revision"},
       "C7 scene 是精简结构，键集合精确")

    # ══ D 意图级 / 真原子事务 ═════════════════════════════════
    print("\n── D 一条指令改一批 ──")
    before = disk()
    gr = run({"op": "group", "ids": ["a", "b"], "group": "膜"})
    eq(gr["ops_executed"], 2, "D1 group 一条指令展开成 2 个原子 op")
    eq(gr["affected"]["nodes"], ["a", "b"],
       "D2 affected 汇总整批，不是最后一小步")
    eq(gr["revision"], before["revision"] + 1,
       "D3 ★ 一次事务只 +1 revision（撤销是一个单元，不是两步）")
    eq([n["group"] for n in disk()["nodes"]], ["膜", "膜"],
       "D4 两个节点真的都归组了")
    rl = run({"op": "relabel", "targets": {"a": "配体 A", "b": "受体 B"}})
    eq(set(rl["affected"]["nodes"]), {"a", "b"}, "D5 relabel 批量改标签")
    cn = run({"op": "connect", "from": "a", "to": "b", "kind": "inhibit"})
    eq(len(cn["diff"]), 1, "D6 connect 语义化建边")
    eq(disk()["edges"][0]["kind"], "inhibit", "D6b 边语义落地")

    snap_before = disk()
    tx = run({"op": "batch", "ops": [
        {"op": "add_node", "id": "c", "label": "核内"},
        {"op": "add_edge", "from": "b", "to": "c"}]})
    eq(tx["ok"], True, "D7 batch 成功")
    eq(tx["ops_executed"], 2, "D7b 两条 op 都执行")
    eq([n["id"] for n in disk()["nodes"]], ["a", "b", "c"],
       "D8 事务提交后盘上状态完整")
    eq(disk()["revision"], snap_before["revision"] + 1,
       "D9 ★ 事务只推进一个 revision")

    snap2 = disk()
    bad_tx = run({"op": "batch", "ops": [
        {"op": "add_node", "id": "tmp", "label": "临时"},
        {"op": "add_edge", "from": "tmp", "to": "nope"}]})
    eq(bad_tx["ok"], False, "D10 ★ 事务中途失败 ⇒ 整笔失败")
    eq(bad_tx.get("rolled_back"), True, "D10b 明说已回滚")
    eq(disk(), snap2, "D10c ★ 盘上状态逐字节不变（真原子，不是逐个落盘）")
    eq(list(TD.glob("*.tx.json")), [],
       "D10d 临时事务文件没留下")
    eq(run({"op": "batch", "ops": []})["ok"], False,
       "D11 负控 空事务被拦")

    # ══ E 快照 / 回滚 ════════════════════════════════════════
    print("\n── E 版本与撤销 ──")
    sp = run({"op": "snapshot", "label": "v1"})
    eq(sp["ok"], True, "E1 snapshot 成功")
    eq(sp["checkpoint"], "v1", "E1b 返回可寻址的 checkpoint id")
    truth("v1" in sp["checkpoints"], "E1c 检查点列表回执")
    good_state = disk()
    run({"op": "set_node", "id": "c", "label": "被改坏"})
    rs = run({"op": "restore", "id": "v1"})
    eq(rs["ok"], True, "E2 restore 成功")
    eq(disk()["nodes"][2]["label"], good_state["nodes"][2]["label"],
       "E2b 内容真的回到快照")
    truth(bool(rs["diff"]) and bool(rs["affected"]),
          "E2c 回滚也发回执（AI 知道变了什么）")
    eq(run({"op": "restore", "id": "nope"})["ok"], False,
       "E3 负控 不存在的检查点被拦")

    # ══ F 双通道反馈 ════════════════════════════════════════
    print("\n── F 出图后的双通道反馈 ──")
    rr = run({"op": "render"})
    eq(rr["ok"], True, "F1 render 成功")
    truth(all(k in rr for k in ("spec", "scene", "feedback")),
          "F2 render 同时给 spec / scene / feedback")
    eq(set(rr["scene"]["node_ids"]), {"a", "b", "c"},
       "F3 结构化通道回的是 id，不是几何坐标")
    truth(set(rr["spec"]["edges"][0]) == {"from", "to", "label", "kind"},
          "F4 投影 spec 仍剥掉内部字段（后端零改动）")

    from rongke import caps                                  # noqa: E402
    from rongke.tools import ToolRegistry                   # noqa: E402
    reg = ToolRegistry()
    caps.load_capability_preset("baseline", ctx={"registry": reg})
    t = reg.get("diagram_svg")
    truth(t is not None and "action" in t.parameters["properties"],
          "F5 一等入口在册且 schema 可见")
    act = {"op": "render", "state_path": str(P)}
    body = json.loads(t.fn(action=act, out=str(TD / "out.svg")))
    truth(all(k in body for k in ("visual", "receipt", "scene")),
          "F6 ★ 工具层真调后回包含 visual / receipt / scene（双通道落地）")
    eq(body["visual"]["png"], "", "F7 PNG 缺席如实留空，不假装给过图")
    truth("PNG 需浏览器" in body["visual"]["png_note"],
          "F7b 缺件原因写明（读不到 ≠ 不符合）")
    truth(set(body["visual"]["writeback"]["gates"]) ==
          {"font_size_floor", "contrast", "text_containment", "collision",
           "data_fidelity", "font_stack_declared", "glyph_coverage"},
          "F8 视觉通道附七道门结论（写后校验不是可选项）")
    truth("revision" in body["receipt"] and "affected" in body["receipt"],
          "F9 结构化通道附回执")
    plain = json.loads(t.fn(spec={"nodes": [{"id": "x", "label": "X"}]},
                           out=str(TD / "plain.svg")))
    truth(not any(k in plain for k in ("visual", "scene", "receipt")),
          "F10 ★ 默认一次性出图路径完全不受协议影响（零副作用）")
    pan = json.loads(t.fn(
        spec={"title": "组图", "cols": 2, "panels": [
            {"id": "A", "spec": {"nodes": [{"id": "a", "label": "甲"},
                                           {"id": "b", "label": "乙", "icon": "cell"}],
                                 "edges": [{"from": "a", "to": "b"}]}},
            {"id": "B", "spec": {"nodes": [{"id": "c", "label": "丙",
                                            "kind": "process"},
                                           {"id": "d", "label": "丁",
                                            "icon": "tumor"}],
                                 "edges": [{"from": "c", "to": "d",
                                            "kind": "phospho"}]}}]},
        out=str(TD / "pan.svg")))
    eq(pan["kind"], "diagram-panels", "F11 多 panel 走同一入口并标对 kind")
    truth(all(isinstance(i, str) for i in pan["next"]),
          "F11b 回包 next 全是字符串（工艺审计红项不许把 dict 拼进文案）")

    # ══ F12 aidiagram v2 默认直通、compose 一站成图与路径围栏 ════
    aid_ws = TD / "aid_ws"
    aid_ws.mkdir(exist_ok=True)
    _old_cwd = pathlib.Path.cwd()
    import os
    try:
        os.chdir(aid_ws)
        g_v2 = json.loads(t.fn(action={"op": "guide"}))
        truth(g_v2.get("ok") and "compose" in g_v2.get("guide", ""),
              "F12a 全新路径 op=guide 直接路由到 aidiagram v2 手册（含 compose）")
        snap_before = t.fn(action={"op": "snapshot", "label": "v0"})
        comp_out = aid_ws / "comp.svg"
        comp_res = json.loads(t.fn(
            action={"op": "compose", "pattern": "closed_loop",
                    "params": {"stages": ["感知", "控制器", "执行器"], "loop_label": "测量反馈"},
                    "title": "闭环演示"},
            out=str(comp_out),
        ))
        truth(comp_res.get("ok") and comp_out.is_file()
              and (aid_ws / "机制图.html").is_file()
              and "layout_manifest" not in comp_res and "render_report" not in comp_res,
              "F12b 工具层 compose 一次调用出 SVG + 机制图.html 且剥除了冗长清单")
        truth(bool(comp_res.get("diagram_state", {}).get("hints")),
              "F12c compose/aidiagram 出图保留编译后的 hints（未被二次 render_diagram 覆盖丢失）")
        q_v2 = json.loads(t.fn(action={"op": "query"}))
        cps = q_v2.get("state", {}).get("checkpoints") or []
        truth(all(isinstance(c, dict) and "state" not in c for c in cps),
              "F12d 增量 query 回包里 checkpoints 已压缩（不向 LLM 倾倒历史全量状态）")
        bad_out1 = json.loads(t.fn(spec={"nodes": [{"id": "x", "label": "X"}]}, out="../evil.svg"))
        bad_out2 = json.loads(t.fn(action={"op": "render", "out": "../evil.svg"}))
        eq((bad_out1.get("ok"), bad_out2.get("ok")), (False, False),
           "F12e 负控：顶层 out 与 action.out 越界路径均被 safe_workspace_path 拦截")
    finally:
        os.chdir(_old_cwd)

    # ══ G 脚手架没长歪 ══════════════════════════════════════
    print("\n── G 没加工具 / 没加门 / 判据在册 ──")
    eq(len(caps.always_on_tool_names()), 15,
       "G1 常驻工具仅含在册常驻能力（没借脚手架优化膨胀工具数）")
    eq("diagram_act" in reg.names(), False,
       "G1b 没有偷偷新增工具（入口语义升级，不是加壳）")
    hits = 0
    for f in (ROOT / "rongke").rglob("*.py"):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "check"
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "gate"):
                hits += 1
    eq(hits, 1, "G2 ★ 全仓 self.gate.check( 仍只 1 处（没借优化加硬门）")
    rg = (ROOT / "regress.py").read_text(encoding="utf-8")
    truth('T("diagram-surface"' in rg, "G3 本判据已挂进全套回归")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] AI 操作面协议判据全部通过")

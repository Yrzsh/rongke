# -*- coding: utf-8 -*-
"""常驻探针：接线全景（`rongke/wiring.py`）的九条判据 + 定向负控。

**判据基准独立于被测对象**：夹具是自己造的 `ToolRegistry`，不 import 真 Agent、
不读 `loop.py` 的 83 个工具、不联网。每条负控只改一件事，且必须只翻自己那一条
判据 —— 防止「一个改动把全表打红」这种没有分辨率的假负控。

承重三件：
  · 会话指纹只锁 name + parameters：改描述**不变**、改参数**必变**；
  · 常驻「声明了」与「真的在册」分开量（本轮 caps 原子回滚修的就是这条缝）；
  · 钩子要有 before/after 两端，只有一端不算反馈闭环。
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import wiring                                  # noqa: E402
from rongke.tools import Tool, ToolRegistry                # noqa: E402

ok_all = True


def check(label: str, got, want) -> bool:
    global ok_all
    good = got == want
    ok_all = ok_all and good
    print(f"  [{'PASS' if good else 'FAIL'}] {label}")
    if not good:
        print(f"         期望 {want!r}，实际 {got!r}")
    return good


class ProbeHook:
    name = "probe-observer"

    def before_call(self, tool, args):
        return None

    def after_call(self, tc):
        return None


def _tool(name="alpha", desc="一个说明文字", params=None, fn=None,
          domain="core", source="builtin") -> Tool:
    return Tool(
        name=name, description=desc,
        parameters={"type": "object", "properties": {"x": {"type": "string"}},
                    "required": ["x"]} if params is None else params,
        fn=(lambda x: x) if fn is None else fn,
        domain=domain, source=source,
    )


def _reg() -> ToolRegistry:
    r = ToolRegistry(hooks=[ProbeHook()])
    r.register(_tool("alpha"))
    r.register(_tool("beta", domain="ppt", source="workbench"))
    return r


def _base(**kw) -> dict:
    """默认夹具：2 个工具 / 1 个钩子 / 常驻声明为空 / 外部无错误。"""
    kw.setdefault("registry", _reg())
    kw.setdefault("hooks", kw["registry"].hooks)
    kw.setdefault("always_on", [])
    kw.setdefault("external_errors", [])
    return wiring.inspect(**kw)


def _only_red(rep: dict, code: str) -> bool:
    """只翻自己那一条：其余 8 条必须仍绿。"""
    reds = [k for k, v in rep["checks"].items() if not v]
    return reds == [next(k for k in wiring.CHECKS if k.startswith(code + "_"))]


def main() -> int:
    print("== ① 正控：接线齐备 ==")
    rep = _base()
    check("九条判据全绿", all(rep["checks"].values()), True)
    check("gaps 为空", rep["gaps"], [])
    check("summary.ok", rep["summary"]["ok"], True)
    check("工具数读回", rep["summary"]["n_tools"], 2)
    check("分类标签数读回", rep["summary"]["n_domains"], 2)
    check("口径说明写清「分类标签 ≠ 域插件数」",
          "域插件数" in rep["summary"]["domain_note"], True)
    check("schema 数 = 在册数", rep["summary"]["n_schemas"], 2)
    check("钩子数读回", rep["summary"]["n_hooks"], 1)
    check("每行都有接线事实",
          all({"name", "schema_ok", "callable", "always_on"} <= set(r)
              for r in rep["tools"]), True)

    print("== ② 会话指纹：两方向都量 ==")
    r = _reg()
    fp0 = wiring.schema_fingerprint(r)
    r.get("alpha").description = "换一句说明，工具集没变"
    check("改描述 ⇒ 指纹不变（自由文本不参与）",
          wiring.schema_fingerprint(r), fp0)
    r.get("alpha").parameters["properties"]["y"] = {"type": "number"}
    check("改 parameters ⇒ 指纹必变（工具集漂移）",
          wiring.schema_fingerprint(r) != fp0, True)
    check("指纹是 16 位十六进制",
          len(fp0) == 16 and all(c in "0123456789abcdef" for c in fp0), True)

    print("== ③ 定向负控：每条只翻自己 ==")
    r1 = _reg()
    r1.get("alpha").description = ""
    check("W1 空描述打红且只红这一条",
          _only_red(_base(registry=r1, hooks=r1.hooks), "W1"), True)

    r2 = _reg()
    r2.get("alpha").parameters = {"type": "string"}
    check("W2 非 object 契约打红且只红这一条",
          _only_red(_base(registry=r2, hooks=r2.hooks), "W2"), True)

    r3 = _reg()
    r3.get("alpha").fn = None
    check("W3 无执行体打红且只红这一条",
          _only_red(_base(registry=r3, hooks=r3.hooks), "W3"), True)

    class DriftSchemas(ToolRegistry):
        def openai_schemas(self, allow=None):
            return super().openai_schemas(allow)[:-1]

    r4 = DriftSchemas(hooks=[ProbeHook()])
    r4.register(_tool("alpha"))
    r4.register(_tool("beta"))
    check("W4 schema 少一条打红且只红这一条",
          _only_red(_base(registry=r4, hooks=r4.hooks), "W4"), True)

    check("W5 常驻声明未落地打红且只红这一条",
          _only_red(_base(always_on=["ghost_tool"]), "W5"), True)
    check("W5 缺口里明说是哪个工具没落地",
          any("ghost_tool" in g["detail"] for g in
              _base(always_on=["ghost_tool"])["gaps"]), True)

    check("W6 无钩子打红且只红这一条",
          _only_red(_base(hooks=[]), "W6"), True)

    only_before = type("OnlyBefore", (), {
        "name": "one-sided", "before_call": lambda self, t, a: None})()
    only_after = type("OnlyAfter", (), {
        "name": "observer", "after_call": lambda self, tc: None})()
    W6 = "W6_钩子具备 before/after 反馈闭环"
    check("W6 只有 before 不算闭环",
          _base(hooks=[only_before])["checks"][W6], False)
    check("W6 只有 after 不算闭环",
          _base(hooks=[only_after])["checks"][W6], False)
    split = _base(hooks=[only_before, only_after])
    check("W6 真实装配形状：围栏管 before + 遥测管 after ⇒ 闭环",
          split["checks"][W6], True)
    check("W6 两端分工时如实标 hooks_mode=runtime",
          split["summary"]["hooks_mode"], "runtime")
    check("W6 两端分工时前后读数分别为真",
          (split["summary"]["hooks_before"], split["summary"]["hooks_after"]),
          (True, True))

    err = [{"file": "broken.py", "error": "ValueError: boom"}]
    rep7 = _base(external_errors=err)
    check("W7 外部错误打红且只红这一条", _only_red(rep7, "W7"), True)
    check("W7 错误原文进 gaps（不静默）",
          any("broken.py" in g["detail"] for g in rep7["gaps"]), True)

    class DupNames(ToolRegistry):
        def names(self):
            return ["alpha", "alpha"]

        def openai_schemas(self, allow=None):
            return [self.get("alpha").openai_schema()] * 2

    r8 = DupNames(hooks=[ProbeHook()])
    r8.register(_tool("alpha"))
    check("W8 重名打红", _base(registry=r8, hooks=r8.hooks)["checks"][
        "W8_工具名无重复"], False)

    with patch.object(wiring, "schema_fingerprint",
                      side_effect=["aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb",
                                   "cccccccccccccccc"]):
        check("W9 指纹读回漂移打红",
              _base()["checks"]["W9_会话指纹读回稳定"], False)

    # W6 的两个模式：荣珂钩子在任务开始时装配，静态自检 0 个是正常态，
    # 但必须靠「源码装配语句还在」证明，不能把判据放宽成恒真。
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as td:
        fake_loop = Path(td) / "loop.py"
        fake_loop.write_text("# 装配语句被删掉了\n", encoding="utf-8")
        rep_decl = _base(hooks=[], hook_policy_source=wiring.DEFAULT_LOOP_PY)
        check("W6 有源码装配证据时静态自检仍绿",
              rep_decl["checks"]["W6_钩子具备 before/after 反馈闭环"], True)
        check("declared 模式如实标注", rep_decl["summary"]["hooks_mode"],
              "declared")
        rep_w6 = _base(hooks=[], hook_policy_source=fake_loop)
        check("W6 装配语句消失 ⇒ 打红且只红这一条",
              _only_red(rep_w6, "W6"), True)
        check("W6 缺口明说读不到装配语句",
              any("装配语句" in g["detail"] for g in rep_w6["gaps"]), True)
        # 空假文件只能证明「读不到」，不能证明「真实 loop.py 里那句被抹掉就红」。
        # 补一条在**真实源码**上做替换的负控（独立第二层验收建议）。
        real_loop = wiring.DEFAULT_LOOP_PY.read_text(encoding="utf-8")
        scrub = Path(td) / "loop_scrubbed.py"
        # 🪤 第一版写成注释掉（`"# self.registry.hooks ="`）—— 子串
        #    `self.registry.hooks =` **仍然在**，负控于是「没抹掉」却自称抹掉了，
        #    同一条判据当场打红。与 11-12「扫 getSource() 连注释扫 ⇒ 用 AST」
        #    是同一枚硬币：**注释掉不等于删除**。换成完全不相干的串。
        scrub.write_text(real_loop.replace(
            "self.registry.hooks =", "HOOK_ASSEMBLY_REMOVED_BY_NEGCTL"), encoding="utf-8")
        check("负控前提：真实 loop.py 里装配语句存在且确实被抹掉",
              "self.registry.hooks =" in real_loop
              and "self.registry.hooks =" not in
              scrub.read_text(encoding="utf-8"), True)
        check("W6 在真实 loop.py 上抹掉装配语句 ⇒ 打红",
              _base(hooks=[], hook_policy_source=scrub)["checks"][
                  "W6_钩子具备 before/after 反馈闭环"], False)

    print("== ④ 输出形态 ==")
    txt = wiring.format_text(rep)
    check("人读版含汇总与全部判据",
          "荣珂接线全景" in txt and all(k in txt for k in rep["checks"]), True)
    html = wiring.render_html(rep)
    check("HTML 含逐工具表与缺口区",
          "<html" in html and "逐工具接线表" in html and "alpha" in html, True)
    check("boundary 明说 ok 不等于质量",
          "质量" in rep["boundary"], True)

    print("== ⑤ 生产接线（防「单测绿、线没接上」）==")
    # 2026-11-14 实测教训：`context.force_brief` 单测全绿，生产 `_loop` 的
    # overflow 分支根本没调它。判据若只量自己造的夹具，就永远抓不到这一层。
    # 所以这里从**盘上源码**读回三处接线，并配一条抹除负控证明断言有牙。
    cli_src = (ROOT / "rongke" / "cli.py").read_text(encoding="utf-8")
    srv_src = (ROOT / "rongke" / "web" / "server.py").read_text(encoding="utf-8")
    reg_src = (ROOT / "regress.py").read_text(encoding="utf-8")
    check("CLI 真的有 --wiring 分支",
          "--wiring" in cli_src and "if args.wiring:" in cli_src, True)
    check("CLI 与 Web 都传了钩子装配源码证据（不是空跑 inspect）",
          "hook_policy_source=DEFAULT_LOOP_PY" in cli_src
          and "hook_policy_source=DEFAULT_LOOP_PY" in srv_src, True)
    check("wiring 套件真的挂进 regress",
          'T("wiring"' in reg_src, True)

    # 🪤 初版负控写成 `A in srv_src.replace(A, "")` ⇒ `A in (s without A)`
    #    恒为 False，与盘上源码内容无关，单独看是一条**不携带信息的恒 PASS**。
    #    独立第二层验收抓到后改成：同一个判据函数对「真实源码」与「真实源码
    #    抹掉那一行」各求一次值，正控必须绿、负控必须红，前提也显式量出来。
    ENDPOINT = 'p == "/api/wiring"'

    def _endpoint_wired(src: str) -> bool:
        return ENDPOINT in src

    bad_srv = srv_src.replace(ENDPOINT, 'p == "/api/never-wired"')
    check("Web 端点接线：真实源码绿 + 抹掉那一行后同一判据翻红",
          (_endpoint_wired(srv_src), _endpoint_wired(bad_srv)), (True, False))
    check("负控前提：改的确实是被测那一行（不是空串自证）",
          srv_src != bad_srv and ENDPOINT not in bad_srv
          and 'p == "/api/never-wired"' in bad_srv, True)

    print(f"[DONE] {'全部通过 ✔' if ok_all else '有失败 ✘'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())

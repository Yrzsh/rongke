# -*- coding: utf-8 -*-
"""常驻探针：导师「真视角」是不是真的在挑错，而不是换个说法夸一遍。

判据基准独立于被测实现：稿子、CSV、回包全是自己造的夹具；每条负控只改一处，
且必须**只翻自己那一条**。承重判据是 R9 —— 内核算出「45 查无出处」之后，
导师回包里必须真的指到这一处；只写「建议进一步完善」不算评审。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import mentor_review as MR       # noqa: E402

ok_all = True


def check(label: str, got, want) -> bool:
    global ok_all
    good = got == want
    ok_all = ok_all and good
    print(f"  [{'PASS' if good else 'FAIL'}] {label}")
    if not good:
        print(f"         期望 {want!r}，实际 {got!r}")
    return good


CSV = ("批次,转化率\n"
       "第1批,30\n第2批,26\n第3批,36\n第4批,32\n")

DRAFT = """# 批次转化率分析

## 1 结果

前段批次转化率在 30% 上下波动，中段抬升至 45% 附近，末段稳定在 50% 以上。
温度与批次近似线性，证明温度上升直接导致了转化率提高。
"""

GOOD_REPLY = """【导师评审】
判定：NOT_READY
审查面：numbers, methodology, claim_evidence
最要紧的一条：中段的 45 查无出处，先修这个。
[P1] 中段转化率 45 无法由原表复算
  镜头：numbers
  位置：第 5 行
  证据：第 5 行「中段抬升至 45% 附近」的 45 不在原表或描述统计里
  为什么重要：这个数字撑着结果段的核心结论
  怎么改：从原表重算该段均值后替换
  复核办法：拿同一份 CSV 重跑数字核验，该条应消失
  未核实：无
[P2] 「直接导致」超出数据能支撑的范围
  镜头：methodology
  位置：第 6 行
  证据：第 6 行「证明温度上升直接导致了转化率提高」，只有单批次观测、无对照
  为什么重要：审稿人会要求补对照实验或撤掉因果说法
  怎么改：改成「提示相关，需对照实验验证」
  复核办法：重跑强断言检测，该行应无命中
  未核实：无
"""


def audit(reply: str = GOOD_REPLY, **kw) -> dict:
    kw.setdefault("source_text", DRAFT)
    kw.setdefault("user_text", "帮我看看这份稿子，指出潜在错误")
    kw.setdefault("known_issues", MR.material_issues(DRAFT, csv_text=CSV))
    return MR.review_audit(reply, **kw)


def only_red(rep: dict, code: str) -> bool:
    reds = [k for k, v in rep["checks"].items() if not v]
    return len(reds) == 1 and reds[0].startswith(code + "_")


def main() -> int:
    print("== ① 什么时候才启动导师视角（11-03「你好」故障）==")
    check("长稿 + 明确求评价 ⇒ 启动",
          MR.should_review("帮我看看这份稿子，指出潜在错误", [DRAFT])["review"], True)
    check("只递稿子不说话 ⇒ 也启动（递东西过来就是要你看）",
          MR.should_review("", [DRAFT])["review"], True)
    check("「你好」⇒ 不启动（不许组会点名）",
          MR.should_review("你好")["review"], False)
    check("纯概念提问 ⇒ 不启动",
          MR.should_review("解释一下什么是转化率")["review"], False)
    check("明确求评价但没递东西 ⇒ 不启动（不凭空评）",
          MR.should_review("帮我评价一下")["review"], False)

    print("== ② 内核先算可复算疑点 ==")
    issues = MR.material_issues(DRAFT, csv_text=CSV)
    hard = [i for i in issues if i["kind"] == "number_unverified"]
    check("编造数字被算出（45 / 50）",
          sorted(i["token"] for i in hard), ["45", "50"])
    check("疑点带行号与可核验原文",
          all(i["line"] > 0 and i["evidence"] for i in hard), True)
    check("因果越界被标成未核实（不冒充已定错误）",
          any(i["kind"] == "overreach" and i["unverified"] for i in issues), True)
    clean = "前段转化率在 30% 上下，末段在 32% 左右，可能与温度相关。"
    check("负控：数字都能复算 ⇒ 硬疑点清零",
          [i for i in MR.material_issues(clean, csv_text=CSV)
           if i["kind"] == "number_unverified"], [])

    print("== ③ 立场段：是判断标准，不是语气规定 ==")
    # ★ `inline=True`：初始注入才把内核疑点写进提示词。出口回调追加到
    #   `result.final` 时必须传 `inline=False`，否则同一段疑点会被复制进答案正文。
    stance = MR.build_stance_text(issues, inline=True)
    check("四个镜头 key 全在（单源）",
          all(k in stance for k, _, _ in MR.LENSES), True)
    check("内核疑点原文进了提示词",
          "第 5 行" in stance and "45" in stance, True)
    check("负控：inline=False 时不列疑点（留给出口追加用）",
          "第 5 行" in MR.build_stance_text(issues, inline=False), False)
    check("默认判定 NOT_READY", MR.DEFAULT_VERDICT in stance, True)
    check("不规定行数/语气/结尾（11-03 教训）",
          not any(s in stance for s in
                  ("不超过", "≤", "必须分", "用温和", "先夸", "语气")), True)
    check("写明 DEGRADED_MODE 不冒充多智能体",
          "不许自称" in stance or "一次模型调用" in stance, True)
    check("立场段长度受控（<1800 字，别退回 3424 字）",
          len(stance) < 1800, True)
    check("魔鬼代言人三问真的进了提示词（独特视角不是抽象标签）",
          all(q in stance for q in MR.DEVIL_QUESTIONS), True)

    print("== ③b 工作区材料 → 可复算疑点 ==")
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        (p / "data.csv").write_text(CSV, encoding="utf-8")
        (p / "draft.md").write_text(DRAFT, encoding="utf-8")
        brief = MR.mentor_brief(p, "帮我看看这份稿子")
        check("读到材料文件", sorted(brief["files"]), ["data.csv", "draft.md"])
        check("CSV 被当作复算锚", brief["csv_loaded"], True)
        check("疑点带文件名，能定位到具体材料",
              all(it.get("file") in brief["files"] for it in brief["issues"])
              and any("45" in it["evidence"] for it in brief["issues"]), True)
    with tempfile.TemporaryDirectory() as td2:
        empty = MR.mentor_brief(td2, "你好")
        check("负控：空工作区如实说没有材料（不拿空表冒充无疑点）",
              empty["n_files"] == 0 and bool(empty["note"]), True)

    print("== ④ 结构化解析 ==")
    verdict, fs = MR.parse_findings(GOOD_REPLY)
    check("判定被解析", verdict, "NOT_READY")
    check("解析出 2 条 finding，不是字符串包含", len(fs), 2)
    check("七字段齐全", [f.missing() for f in fs], [[], []])
    check("镜头是结构化字段", [f.lens for f in fs], ["numbers", "methodology"])

    print("== ⑤ 正控：一份合格的真导师回包 ==")
    rep = audit()
    check("十条判据全绿", rep["ok"], True)
    check("回包被如实标成单视角（DEGRADED）",
          "DEGRADED" in rep["mode"] and rep["independent"] is False, True)
    check("覆盖镜头数 >= 2", rep["n_lenses"] >= 2, True)

    print("== ⑥ 定向负控：每条只翻自己 ==")
    check("R1 没 finding 也没 PASS ⇒ 红",
          only_red(audit(GOOD_REPLY.split("[P1]")[0], known_issues=[]), "R1"), True)
    check("R2 缺证据字段 ⇒ 红",
          only_red(audit(GOOD_REPLY.replace("  证据：第 5 行", "  xx：第 5 行", 1)), "R2"), True)
    check("R3 位置不在这份稿子里 ⇒ 红",
          only_red(audit(GOOD_REPLY.replace("位置：第 5 行", "位置：第 999 行", 1)), "R3"), True)
    check("R4 证据写成猜测 ⇒ 红",
          only_red(audit(GOOD_REPLY.replace("证据：第 5 行", "证据：应该是第 5 行", 1)), "R4"), True)
    check("R5 无信息量套话 ⇒ 红",
          only_red(audit(GOOD_REPLY.replace("[P1] 中段转化率 45 无法由原表复算",
                                           "[P1] 总体不错，建议进一步完善", 1)), "R5"), True)
    check("R6 PASS 却挂着 P1 ⇒ 红",
          only_red(audit(GOOD_REPLY.replace("判定：NOT_READY", "判定：PASS", 1)), "R6"), True)
    check("R7 只写一个镜头 ⇒ 红",
          only_red(audit(GOOD_REPLY.replace(
              "审查面：numbers, methodology, claim_evidence", "审查面：numbers", 1)
              .replace("  镜头：methodology", "  镜头：numbers", 1)), "R7"), True)
    check("R8 自称多位独立评审 ⇒ 红",
          only_red(audit(GOOD_REPLY + "\n多位独立评审已复核。\n"), "R8"), True)
    check("R9 内核算出 45 但回包没指到 ⇒ 红（有效性，不是覆盖率）",
          only_red(audit(GOOD_REPLY.replace("45", "四十五").replace("第 5 行", "第 4 行")), "R9"), True)
    check("R10 没有可评审对象却调评审 ⇒ 红",
          audit(user_text="你好", source_text="")["checks"]["R10_只在有可评审对象时启动"],
          False)

    print("== ⑦ 不许逼着导师编问题 ==")
    pass_reply = """【导师评审】
判定：PASS
审查面：claim_evidence, counterexample
最要紧的一条：无
"""
    pr = audit(pass_reply, known_issues=[])
    check("PASS + 0 finding + 写了审查面 ⇒ 绿", pr["ok"], True)
    check("PASS 且没写审查面 ⇒ R7 红",
          audit(pass_reply.replace("审查面：claim_evidence, counterexample\n", ""),
                known_issues=[])["checks"]["R7_至少覆盖两个审查镜头"], False)

    print("== ⑧ 生产接线：不是「模块在、线没接上」 ==")
    # 11-14 上一轮刚修过 force_brief「单测全绿但生产没调」，这里用真
    # `initial_messages()` 端到端钉住，并配源码级双求值负控（不用恒真写法）。
    from rongke.contract import TaskContract
    from rongke.loop import initial_messages

    def _assembled(goal: str, ws=None) -> str:
        # `initial_messages` 返回 [system, 第一条 user]；导师段拼在 user 侧
        # （loop.py:724-727）。只看 [0] 会「没测到」—— 判据要覆盖真实落点。
        msgs = initial_messages(TaskContract(raw_goal=goal), ws, kb_only=True)
        return "\n".join(str(m.get("content", "")) for m in msgs)

    short = _assembled("你好")
    check("短目标/寒暄：立场段一个字都不注入（11-03 故障不重演）",
          MR.STANCE_NAME not in short, True)
    check("短目标：原有导师工具说明仍在（没被替换掉）",
          "═══ 导师模式（本次会话已开启）═══" in short, True)
    with tempfile.TemporaryDirectory() as td3:
        p = Path(td3)
        (p / "data.csv").write_text(CSV, encoding="utf-8")
        (p / "draft.md").write_text(DRAFT, encoding="utf-8")
        goal = "帮我看看这份稿子，指出潜在错误\n" + DRAFT
        full = _assembled(goal, p)
        check("长稿 + 材料：立场段真的进了 SYSTEM",
              MR.STANCE_NAME in full, True)
        check("内核算出的疑点（45 查无出处）真的写进了提示词",
              "45" in full and "draft.md" in full, True)
        check("四个镜头与三问都在最终提示词里",
              all(k in full for k, _, _ in MR.LENSES)
              and all(q in full for q in MR.DEVIL_QUESTIONS), True)
    loop_src = (ROOT / "rongke" / "loop.py").read_text(encoding="utf-8")
    # ★ 2026-11-14 同日改：接线点从 `if _MR.should_review(...)["review"]:` 变成
    #   `if _trig["review"] or _reh:`（预演也算）。判据跟着改口径，
    #   **但仍然是「源码级双求值」**：真源绿、抹掉判定翻红，两个方向都要成立。
    wire = 'if _trig["review"] or _reh:'

    def _wired(src: str) -> bool:
        return wire in src and "_MR.build_stance_text" in src

    bad_src = loop_src.replace(wire, "if False:")
    check("源码级接线：真实 loop.py 绿 + 抹掉判定后同一判据翻红",
          (_wired(loop_src), _wired(bad_src)), (True, False))

    print("== ⑨ 回包出口接线：评语回来之后真的被核了 ==")
    # 输入侧接线只能证明「导师被要求挑错」；评语里有没有挂位置/证据、
    # 有没有冒充「多位独立评审」，必须**在回包出口**核一次。这条走 AST：
    # 11-14 早前刚踩过「注释掉不等于删除」—— 字符串判据会把 `# x = y`
    # 判成在册。所以按 Call/Assign 节点认，不按文本包含认。
    import ast

    def _out_wired(src: str) -> dict:
        """主路径接线 = `_rev = review_audit(...)` 且 `result.mentor_review = _rev`。

        第一版只数「有几处 Assign 到 result.mentor_review」，负控立刻打红：
        删掉主路径那句后仍判 True —— 因为 `except` 分支里的
        `result.mentor_review = {..unknown..}` 也是 Assign。**把「兜底留痕」
        当成「主路径接线」是典型的假绿**。所以改成钉整条赋值链：
        值必须来自 review_audit 调用的那个变量名，兜底的字典字面量不算。
        """
        try:
            tree = ast.parse(src)
        except SyntaxError:
            return {"calls": 0, "chained": 0, "wired": False}
        calls = 0
        rev_names: set[str] = set()          # 承接 review_audit 返回值的变量名
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                fn = node.value.func
                nm = getattr(fn, "attr", None) or getattr(fn, "id", None)
                if nm == "review_audit":
                    calls += 1
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            rev_names.add(t.id)
        chained = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name):
                for t in node.targets:
                    if (isinstance(t, ast.Attribute) and t.attr == "mentor_review"
                            and isinstance(t.value, ast.Name) and t.value.id == "result"
                            and node.value.id in rev_names):
                        chained += 1
        return {"calls": calls, "chained": chained,
                "wired": calls > 0 and chained > 0}

    real = _out_wired(loop_src)
    check("真实 loop.py：review_audit 的返回值真的挂到 result.mentor_review",
          (real["wired"], real["calls"] >= 1, real["chained"] >= 1),
          (True, True, True))
    # 负控两个方向：① 断在赋值这一层 ② 断在调用这一层。
    # 注意 ① 只删主路径那句：`except` 分支仍会赋值，判据必须照样翻红
    # —— 这正是第一版判据被负控打红的地方。
    no_assign = loop_src.replace("result.mentor_review = _rev", "pass  # NEGCTL")
    no_call = loop_src.replace("_MR3.review_audit(", "NEGCTL_NOT_A_CALL(")
    check("负控：只删主路径赋值 ⇒ 翻红（兜底分支的赋值不算数）",
          (_out_wired(no_assign)["wired"], _out_wired(loop_src)["wired"]),
          (False, True))
    check("负控：只删调用 ⇒ 翻红",
          (_out_wired(no_call)["wired"], _out_wired(loop_src)["wired"]),
          (False, True))

    # `to_dict()` 是**手写字段表**：只在类里动态挂属性，归档与 /api 都看不见
    # —— 那又是「算过了但谁也看不见」。字段声明与字段表两头都要在。
    def _runsurface(src: str) -> tuple[bool, bool]:
        tree = ast.parse(src)
        declared = exported = False
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "RunResult":
                for st in node.body:
                    if isinstance(st, ast.AnnAssign):
                        tg = st.target
                        if isinstance(tg, ast.Name) and tg.id == "mentor_review":
                            declared = True
                    if isinstance(st, ast.FunctionDef) and st.name == "to_dict":
                        for sub in ast.walk(st):
                            if isinstance(sub, ast.Dict):
                                for k in sub.keys:
                                    if (isinstance(k, ast.Constant)
                                            and k.value == "mentor_review"):
                                        exported = True
        return declared, exported

    check("RunResult 声明了 mentor_review 字段且 to_dict() 带这个 key",
          _runsurface(loop_src), (True, True))
    check("负控：删掉 to_dict 里那行 ⇒ 只翻导出这一项",
          _runsurface(loop_src.replace('"mentor_review": self.mentor_review,',
                                       '"NEGCTL": None,')),
          (True, False))

    print("== ⑩ 方法论技能表：声明了就必须有实物、必须进了提示词 ==")
    # `MENTOR_METHOD_SKILLS` 的注释自己写着「名字打错时模型只会一直报
    # 找不到技能」—— 那这个风险就得有判据兜住，不能只靠注释自律。
    # 判据基准**独立于被测量**：文件系统是唯一真相，不看提示词自述。
    from rongke.loop import MENTOR_METHOD_SKILLS, mentor_mode_text

    def _skill_audit(pairs, text: str, root: Path) -> dict:
        missing_dir = [n for n, _ in pairs
                       if not (root / "vendor" / "skills" / n / "SKILL.md").exists()]
        missing_txt = [n for n, _ in pairs if n not in text]
        return {"n": len(pairs), "missing_dir": missing_dir,
                "missing_txt": missing_txt,
                "ok": bool(pairs) and not missing_dir and not missing_txt}

    real = _skill_audit(MENTOR_METHOD_SKILLS, mentor_mode_text(), ROOT)
    check(f"声明的 {real['n']} 个方法论技能，每个都有 vendor/skills/<name>/SKILL.md",
          (real["missing_dir"], real["n"] >= 10), ([], True))
    check("每个名字都真的写进了导师提示词（不是只写在表里）",
          real["missing_txt"], [])
    # 负控：一个不存在的名字必须被抓出来；一个没写进提示词的名字也必须被抓出来。
    bogus = MENTOR_METHOD_SKILLS + (("no-such-skill-xyz", "造出来的假技能"),)
    check("负控：假名字 ⇒ 目录判据翻红",
          (_skill_audit(bogus, mentor_mode_text(), ROOT)["ok"], real["ok"]),
          (False, True))
    check("负控：名字没进提示词 ⇒ 提示词判据翻红",
          (_skill_audit(MENTOR_METHOD_SKILLS, "（这里什么都不写）", ROOT)["missing_txt"]
           != [], real["missing_txt"] == []),
          (True, True))
    # 这三件「挑错」器械必须在册 —— 它们对应的正是本轮 A/B 里被抓出来的错型。
    names = {n for n, _ in MENTOR_METHOD_SKILLS}
    check("挑错三件套在册（混杂 / 功效 / 单位）",
          {"experimental-design", "statistical-power",
           "uncertainty-and-units"} <= names, True)

    print(f"[DONE] {'全部通过 ✔' if ok_all else '有失败 ✘'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())

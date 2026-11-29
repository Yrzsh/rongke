# -*- coding: utf-8 -*-
"""常驻探针：组会预演 / 开题答辩 —— 用户点名的两个真实场景。

判据基准独立于被测实现：回包、材料、疑点全是自己造的夹具；每条负控只改一处，
且必须**只翻自己那一条**。

这一套钉的是 2026-11-14 同日修掉的三个真缺陷（探针 `_probe_rehearsal.py`
先在真回包与真材料上量到它们，再写进这里）：

  ① 「递了成篇材料」的判据里含 **换行** ⇒ `"\n" in goal` 恒真 ⇒ 任何带换行的
     请求都被当成递了稿子，11-03 的「你好 → 组会点名」以另一种形状长回来。
     `loop.initial_messages()` 传进来的第一件 artifact **就是 goal 本身**，
     所以这条判据只要还看换行，就永远不会为假。
  ② `material_issues` 只认 CSV 当复算锚 ⇒ 讲稿/大纲/开题报告里的 Markdown 表
     一个数都照不进来，立场段却照样宣称「内核已算出疑点」—— 空头支票。
  ③ 预演回包用 `[Q1]` / 「问题：/怎么答：」，解析器只认 `[P1]` / 「怎么改：」
     ⇒ 一份正确的预演被判成 0 条 finding、七字段缺失。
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


def only_red(rep: dict, code: str) -> bool:
    reds = [k for k, v in rep["checks"].items() if not v]
    return len(reds) == 1 and reds[0].startswith(code + "_")


# ── 夹具：一份组会汇报大纲（表在正文里，没有独立 CSV） ────────────
OUTLINE = """# 组会汇报：底盘菌株转化率

| 批次 | 转化率 |
| --- | --- |
| 第1批 | 30 |
| 第2批 | 26 |
| 第3批 | 36 |
| 第4批 | 32 |

## 结果

前段在 30% 上下波动，中段抬升至 45% 附近，末段稳定在 50% 以上。
温度与批次近似线性，证明温度上升直接导致了转化率提高。
"""

GOOD_REHEARSAL = """【组会预演】
判定：NOT_READY
审查面：group_meeting, defence, numbers, methodology
最要紧的一条：中段 45 这个数台下五分钟就能算出来对不上。
[Q1] 中段的 45% 是哪几批的均值？
  镜头：group_meeting
  位置：第 12 行「中段抬升至 45% 附近」
  证据：表里 4 个值 30/26/36/32，最大值 36，任何切分都得不到 45
  为什么重要：这是结果段的核心数字，答不上来整段作废
  怎么答：按实际值重写，或说清 45 来自哪几批、为什么没进表
  复核办法：拿同一张表重算分段均值，45 应消失
  未核实：无
[Q2] 为什么用这一个底盘菌株，而不是更常用的那两个？
  镜头：defence
  位置：第 1 行「底盘菌株转化率」
  证据：全文没有出现任何比较对象，也没有引用支撑
  为什么重要：开题第一个问题就是它，不答等于选题必要性悬空
  怎么答：一句话说清相较谁、在哪个性状上更强，并给出出处〔库·kb001 p.12〕
  复核办法：在报告里搜「相较/相比/而不是」，至少要有一处
  未核实：无
"""


GOOD_PLAIN = """【导师评审】
判定：NOT_READY
审查面：numbers, methodology
最要紧的一条：中段 45 这个数对不上。
[P1] 中段的 45% 无法由表复算
  镜头：numbers
  位置：第 12 行「中段抬升至 45% 附近」
  证据：表里最大值 36，任何切分都得不到 45
  为什么重要：撑着结果段的核心结论
  怎么改：按实际值重写
  复核办法：重算分段均值，45 应消失
  未核实：无
"""


def audit_rehearsal(reply: str = GOOD_REHEARSAL, **kw) -> dict:
    kw.setdefault("source_text", OUTLINE)
    kw.setdefault("user_text", "明天组会要讲这个，帮我预演一下会被问什么")
    kw.setdefault("known_issues", MR.material_issues(OUTLINE))
    return MR.review_audit(reply, **kw)


def main() -> int:
    print("== ① 「递了成篇材料」不许靠换行判定（11-03 故障的另一种形状）==")
    # 这一组全是**一句话请求 + 换行**：一件稿子都没有。
    for goal in ("在吗\n问个问题", "帮我看一下这个\n怎么改比较好",
                 "你好\n\n", "我想问个事\n顺便问下别的"):
        check(f"负控：{goal!r} ⇒ 不启动评审",
              MR.should_review(goal, [goal])["review"], False)
    # ★ 2026-11-15 改：原来这里是「80 字的一整行 ⇒ 启动」，那条正控本身就是那个缺陷。
    #   真实使用里用户一句「我要做蛹虫草原生质体融合的课题，明年开题。帮我把大纲定下来…」
    #   就有 65 字，被当成"递了成篇材料"，于是建大纲的活被按 P0/R1-R12 评审格式盘了一遍。
    #   真实稿子的形状是**多行**，一句话需求是**一行** —— 判据改成「够长 且 多行」。
    check("负控：80 字的**一整行**（用户一口气说完需求）⇒ 不算成篇材料",
          MR.should_review("帮我看看", ["这" * 80])["review"], False)
    check("正控：够长且多行（真实稿子的形状）⇒ 启动",
          MR.should_review("帮我看看", ["这" * 40 + "\n" + "那" * 40])["review"], True)
    check("正控：一张 Markdown 表本身就算可评审对象（篇幅短但成篇）",
          MR.should_review("看看", ["| 批次 | 值 |\n| --- | --- |\n| 1 | 30 |"])["review"],
          True)
    check("负控：只有一句请求（无材料）⇒ 不算可评审对象，但标出 sole_request",
          (MR.should_review("帮我评价一下")["review"],
           MR.should_review("帮我评价一下").get("sole_request")),
          (False, True))

    print("== ② 只说了一句请求：给短立场段，不许凭空开评审 ==")
    short_stance = MR.build_stance_text(review=False)
    check("短形态说清「还没把东西递过来」", "还没把东西递过来" in short_stance, True)
    check("短形态不塞四镜头回包模板",
          "[P0|P1|P2]" not in short_stance, True)
    check("短形态也守住「不冒充多评审」", "多位独立评审" in short_stance, True)

    print("== ③ Markdown 表也是「原表」（讲稿/大纲里没有独立 CSV）==")
    iss = MR.material_issues(OUTLINE)
    check("表里的数照进来之后，45 与 50 被判查无出处",
          sorted(i["token"] for i in iss if i["kind"] == "number_unverified"),
          ["45", "50"])
    clean_md = ("| 批次 | 转化率 |\n| --- | --- |\n| 第1批 | 30 |\n| 第2批 | 26 |\n\n"
                "前段在 30 上下，末段在 26 左右，批次均值 28。")
    check("负控：正文数字都能由这张表复算 ⇒ 硬疑点清零",
          [i for i in MR.material_issues(clean_md)
           if i["kind"] == "number_unverified"], [])
    check("负控：既没 CSV 也没表 ⇒ 不做数字核验（不许凭空判编造）",
          [i for i in MR.material_issues("中段 45%，末段 50%。")
           if i["kind"] == "number_unverified"], [])

    print("== ④ 预演话语信号：窄，不收普通任务 ==")
    for goal in ("明天组会要讲这个，帮我预演一下",
                 "马上开题了，怕被答辩老师问住",
                 "帮我模拟答辩提问",
                 "这份汇报我提前想被问什么"):
        check(f"正控：{goal[:16]}… ⇒ 认成预演", MR.is_rehearsal_text(goal), True)
    for goal in ("写一篇关于转化率的论文", "汇报一下这个月的进展",
                 "帮我画一张图", "你好"):
        check(f"负控：{goal!r} ⇒ 不算预演", MR.is_rehearsal_text(goal), False)

    # ★★ 2026-11-15 真实使用跑出来的缺陷：旧词表里有一个**裸的「组会」**，
    #   于是「把我导师的批注和**组会记录**存下来」——一个整理资料的任务——
    #   被判成「我要上讲台」，给了讲台立场段，回包还被按 P0/R1-R12 的评审格式
    #   去盘，最后给用户附上一段「这一份现在还交不出去」。
    #   实测证据：runs/20261115-191140，用户要的是档案，拿到的是评语。
    #   修法不是删掉「组会」，而是要求它和「上台/被问/时间」同时出现
    #   （同 `_DECK_WORDS` 的宽度纪律）。
    print("== ④b 「组会」当名词用 ≠ 我要上讲台（2026-11-15 真实故障）==")
    for goal in ("把我导师的批注和组会记录存下来",
                 "把组会记录整理成一份纪要",
                 "上次组会说的那个实验我要重做",
                 "组会讨论里他提了三件事，帮我归档"):
        check(f"负控：{goal[:18]}… ⇒ 不算预演（组会是名词）",
              MR.is_rehearsal_text(goal), False)
    for goal in ("明天组会要讲这个", "我下周轮到组会汇报，会被问什么",
                 "下周三组会，帮我看看"):
        check(f"正控：{goal[:18]}… ⇒ 仍认成预演（组会是场景）",
              MR.is_rehearsal_text(goal), True)

    # ★★ 2026-11-16：用户点名的主用途「计划后续实验 / 深入理解课题应付开题」。
    #   实测旧词表对「深入理解课题，应付开题」「帮我吃透这个课题，开题老师会问什么」
    #   「开题准备」一个都不认 ⇒ 拿到「先要材料」短立场段，方向错了。
    print("== ④c 理解课题 / 开题准备 / 规划实验（2026-11-16 主用途）==")
    for goal in ("深入理解课题，应付开题",
                 "帮我吃透这个课题，开题老师会问什么",
                 "开题准备：帮我过一遍课题的细枝末节",
                 "帮我理解一下这个课题",
                 "为开题做准备，先过一遍课题"):
        check(f"正控：{goal[:16]}… ⇒ 认成预演（理解课题）",
              MR.is_rehearsal_text(goal), True)
    for goal in ("帮我理解一下这篇文献", "理解一下这段话",
                 "把开题准备材料归档", "开题报告怎么写",
                 "理解课题组的安排", "明年开题，我现在该做什么"):
        check(f"负控：{goal!r} ⇒ 不算预演", MR.is_rehearsal_text(goal), False)
    for goal in ("我要计划后续实验", "帮我规划接下来的实验，看看还差什么数据",
                 "帮我设计一组对照实验", "还缺什么数据"):
        check(f"正控：{goal[:16]}… ⇒ 认成规划实验",
              MR.is_experiment_plan_text(goal), True)
    for goal in ("写一篇关于转化率的论文", "帮我画一张图",
                 "汇报一下这个月的进展", "上次组会说的那个实验我要重做"):
        check(f"负控：{goal!r} ⇒ 不算规划实验",
              MR.is_experiment_plan_text(goal), False)
    # 指路段：命中才给，认不出闭嘴；两条路各自点名该用的工具。
    check("规划路点名 outline_status / outline_to_lab / experimental-design",
          all(s in MR.topic_route_text("我要计划后续实验")
              for s in ("outline_status", "outline_to_lab", "experimental-design")), True)
    check("理解路点名 defence / topic_status / lab_report",
          all(s in MR.topic_route_text("帮我吃透这个课题，应付开题")
              for s in ("defence", "topic_status", "lab_report")), True)
    check("负控：寒暄 ⇒ 一条路都不给", MR.topic_route_text("你好"), "")
    check("两条意图同现 ⇒ 两条路都给",
          all(s in MR.topic_route_text("计划后续实验，再帮我吃透课题")
              for s in ("outline_to_lab", "defence")), True)


    print("== ⑤ 预演回包能解析（Q 标号 / 问 / 追问）==")
    v, fs = MR.parse_findings(GOOD_REHEARSAL)
    check("判定被解析", v, "NOT_READY")
    check("两条问题都被读出来", len(fs), 2)
    check("每条七字段齐全（判据一条没松）", [f.missing() for f in fs], [[], []])
    check("Q 标号进 question，不是混进 severity",
          ([f.question for f in fs], [f.severity for f in fs]),
          (["Q1", "Q2"], ["", ""]))
    check("is_question 为真", [f.is_question for f in fs], [True, True])
    v2, fs2 = MR.parse_findings(
        "【开题预演】\n判定：NOT_READY\n【问1】为什么选这个物种？\n  镜头：defence\n"
        "  问题：答辩老师第一句就是这个\n")
    check("【问1】这种中文叫法也认", (len(fs2), fs2[0].question), (1, "问1"))
    check("「问题：」能填进 issue（原来是空标题也照样过）",
          fs2[0].issue != "", True)

    print("== ⑥ 预演判据：给 PASS 打回去 ==")
    rep = audit_rehearsal()
    check("正控：一份合格的预演全绿", rep["ok"], True)
    check("被认出是预演", rep["rehearsal"], True)
    check("问题条数被单独计数", rep["n_questions"], 2)
    check("仍是单视角（不冒充多智能体）", "DEGRADED" in rep["mode"], True)
    empty = audit_rehearsal(
        "【组会预演】\n判定：PASS\n审查面：group_meeting, defence\n"
        "最要紧的一条：没有要紧的。\n")
    check("负控：预演给 0 条问题 + PASS ⇒ R12 翻红",
          empty["checks"].get("R12_预演必须真的给出会被问住的问题"), False)
    check("而且它不止翻 R12 一条（PASS 也救不了没内容）", len(empty["gaps"]) >= 1, True)
    # R11：预演里用 P 档冒充严重度 ⇒ 翻红，且只翻它。
    as_p = audit_rehearsal(GOOD_REHEARSAL.replace("[Q1]", "[P0]")
                                           .replace("[Q2]", "[P1]"))
    check("负控：预演条目写 [P0] ⇒ 只翻 R11",
          ([k for k, x in as_p["checks"].items() if not x],
           as_p["checks"].get("R11_问题条目用 Q 标号而不是 P 档")),
          (["R11_问题条目用 Q 标号而不是 P 档"], False))

    print("== ⑦ 定向负控：预演里其余判据一条都不许松 ==")
    check("Q 条目缺证据 ⇒ 只翻 R2",
          only_red(audit_rehearsal(GOOD_REHEARSAL.replace(
              "  证据：表里 4 个值", "  xx：表里 4 个值", 1)), "R2"), True)
    check("Q 条目的位置不在这份材料里 ⇒ 只翻 R3",
          only_red(audit_rehearsal(GOOD_REHEARSAL.replace(
              "位置：第 12 行", "位置：第 999 行", 1)), "R3"), True)
    check("Q 条目的证据写成猜测 ⇒ 只翻 R4",
          only_red(audit_rehearsal(GOOD_REHEARSAL.replace(
              "  证据：表里 4 个值", "  证据：应该是表里 4 个值", 1)), "R4"), True)
    check("只说「老师可能会问创新点」这种放之四海皆准的话 ⇒ 套话判据负责",
          MR.VAGUE_RE.search("建议进一步完善") is not None, True)

    print("== ⑧ 预演镜头真的进了提示词，而且是主角 ==")
    reh_stance = MR.build_stance_text(None, rehearsal=True)
    check("两个预演镜头 key 都在",
          all(k in reh_stance for k, _, _ in MR.REHEARSAL_LENSES), True)
    check("四镜头仍在（预演不是替代，是叠加）",
          all(k in reh_stance for k, _, _ in MR.LENSES), True)
    check("回包模板换成 Q 标号", "[Q1]" in reh_stance and "[P0|P1|P2]" not in reh_stance,
          True)
    check("写明「允许一路追问到答不出来为止」", "答不出来" in reh_stance, True)
    check("不规定语气/行数（11-03 教训）",
          not any(s in reh_stance for s in
                  ("不超过", "≤", "必须分", "用温和", "先夸", "语气")), True)
    check("预演立场段长度受控（<2400 字）", len(reh_stance) < 2400, True)

    print("== ⑨ 读回不合格时，缺什么要能读出来（不是只记红）==")
    add = MR.audit_addendum(empty)
    check("追加段说清「没法复核 ≠ 内容错」", "不是「内容一定错」" in add, True)
    check("追加段列出缺的判据", "R12" in add, True)
    check("追加段不冒充多轮评审", "多位独立评审" in add or "又一次模型评价" in add, True)
    check("合格的评审不该有追加段",
          MR.build_stance_text(None) != "" and add != "", True)

    print("== ⑩ 出口不许用现算的触发条件判自己（R10 的负控）==")
    # 对「你好」硬开一场**常规**评审：写了条 finding 也不算合规 ——
    # 判据不许被自己的结论满足。这里用常规回包而不是预演回包，否则 R12 会一起翻，
    # 那条负控就没有分辨率了（同 §⑦ 的分辨率纪律）。
    hello_rep = MR.review_audit(
        GOOD_PLAIN, source_text="你好", user_text="你好", known_issues=[])
    check("负控：对「你好」开常规评审 ⇒ R10 翻红（写了 finding 也救不回来）",
          hello_rep["checks"].get("R10_只在有可评审对象时启动", True), False)
    check("而且它是靠 R10 翻的，不是被 R12 顺手带翻（这条回包不是预演）",
          hello_rep["rehearsal"], False)
    # 反向正控：真说了「明天组会要讲」⇒ 就算工作区一个字材料都没读进来，
    # 也不能把「启动」判成违规。两条一起才证明 R10 认的是「有人说要上台」。
    ok_rep = MR.review_audit(
        GOOD_REHEARSAL, source_text="", user_text="明天组会要讲，帮我预演一下",
        known_issues=[])
    check("正控：明确说在预演 ⇒ R10 不翻（不是把「启动」一律判违规）",
          ok_rep["checks"].get("R10_只在有可评审对象时启动", False), True)

    print("== ⑪ 理解课题预演：课题台账就是材料（2026-11-16）==")
    import inspect
    import tempfile
    from rongke import topic as T, outline as O, loop as L
    from rongke.contract import TaskContract
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        T.ensure_topic("study-demo", title="融合子鉴定", question="怎么证明融合成功",
                       root=tmp)
        T.write_doc("study-demo", "plan",
                    "# 计划\n打算做原生质体融合，再用分子标记鉴定。\n对照设野生型。",
                    root=tmp)
        O.save("study-demo", sections=[
            {"id": "s1", "title": "融合子鉴定", "kind": "result",
             "needs": [{"kind": "stat", "what": "融合率", "status": "missing"}]},
            {"id": "s2", "title": "引言", "kind": "intro", "needs": []},
        ], experiments=[], root=tmp)
        from rongke import lab as LB
        LB.record("study-demo", "todo", root=tmp, id="T01",
                  what="摸原生质体制备的酶解条件")
        T.add_blocker("study-demo", "融合子继代后性状分离，鉴定标记不稳",
                      root=tmp)
        goal = "帮我吃透这个课题，开题老师会问什么"
        b = MR.mentor_brief(None, goal, topic_slug="study-demo", root=tmp)
        check("课题材料进了 topic_sources（PLAN + OUTLINE + 对账）",
              b["topic_files"],
              ["课题·PLAN.md", "课题·OUTLINE.md", "课题·现状对账（内核复算）"])
        check("对账摘要也在 topic_sources 里（R3 的 source_text 才含它）",
              b["topic_digest"] in b["topic_sources"], True)
        check("PLAN 原文真在里面（出口 R3 核位置要用）",
              any("原生质体融合" in s for s in b["topic_sources"]), True)
        check("对账摘要点出 starved 的节（现在写不出来）",
              "融合子鉴定" in b["topic_digest"] and "现在写不出来" in b["topic_digest"], True)
        check("对账摘要如实报台账 0 条测量（不造假）", "0 条测量" in b["topic_digest"], True)
        check("对账摘要带待办原文（不只条数 —— 追问会引那句话）",
              "T01「摸原生质体制备的酶解条件」" in b["topic_digest"], True)
        check("对账摘要带卡点原文", "融合子继代后性状分离" in b["topic_digest"], True)
        check("旧字段语义不变：工作区空 ⇒ n_files=0、issues 不受课题材料污染",
              (b["n_files"], b["issues"]), (0, []))
        # 负控：不传 slug ⇒ 课题字段全空（普通评审行为一字不变）
        b0 = MR.mentor_brief(None, goal, root=tmp)
        check("负控：不传 slug ⇒ 不接课题材料",
              (b0["topic_sources"], b0["topic_digest"]), ([], ""))
        b_bad = MR.mentor_brief(None, goal, topic_slug="no-such", root=tmp)
        check("负控：课题不存在 ⇒ 不造空壳", b_bad["topic_digest"], "")
        # 出口 R3：追问指到 PLAN 原句 ⇒ 位置可核（材料来自课题，不是工作区）
        reply = ("【开题预演】\n判定：NOT_READY\n审查面：defence, methodology\n"
                 "最要紧的一条：对照为什么是野生型说不清。\n"
                 "[Q1] 为什么对照设野生型，而不是近缘种？\n"
                 "  镜头：defence\n"
                 "  位置：PLAN.md「对照设野生型」\n"
                 "  证据：计划只写了设野生型，没说为什么\n"
                 "  为什么重要：开题第一问就是对照的合理性\n"
                 "  怎么答：说清相较谁、控制什么变量，给出处\n"
                 "  复核办法：在 PLAN 里搜「对照」，补一句理由\n"
                 "  未核实：无\n")
        rep_t = MR.review_audit(reply, source_text="\n".join(b["topic_sources"]),
                                user_text=goal, known_issues=[])
        check("正控：追问指到课题 PLAN 原句 ⇒ R3 不翻",
              rep_t["checks"].get("R3_每条位置可在这份稿子里定位"), True)
        check("且被认出是预演（R12 要求问答形态，这份满足）",
              rep_t["rehearsal"] and rep_t["n_questions"] >= 1, True)
        # ★ 真模型实测撞到的假红（2026-11-16）：追问引「卡点那句话」「待办那句话」，
        #   位置真实存在于台账，但旧 source_text 只有 PLAN/OUTLINE ⇒ R3 翻红。
        #   对账进 topic_sources 后，这两类引用必须可定位。
        reply_ledger = ("【开题预演】\n判定：NOT_READY\n审查面：defence, group_meeting\n"
                        "最要紧的一条：身份证据没立起来。\n"
                        "[Q1] 你凭什么把那几株叫融合子？\n"
                        "  镜头：defence\n"
                        "  位置：卡点 B001「融合子继代后性状分离，鉴定标记不稳」\n"
                        "  证据：台账里候选株 0 株，没有任何身份证据\n"
                        "  为什么重要：身份不成立，分离观察无处归属\n"
                        "  怎么答：先补核相，双亲本同批对照\n"
                        "  复核办法：lab_record 记一条 observe 再看 lab_report\n"
                        "  未核实：无\n"
                        "[Q2] 酶解条件定了没有？\n"
                        "  镜头：group_meeting\n"
                        "  位置：待办 T01「摸原生质体制备的酶解条件」\n"
                        "  证据：台账里 0 条酶解参数，待办未闭环\n"
                        "  为什么重要：参数不定，融合率无从算起\n"
                        "  怎么答：先测致死临界值再定酶解套\n"
                        "  复核办法：在台账里搜「酶解」看有没有参数落盘\n"
                        "  未核实：无\n")
        rep_l = MR.review_audit(reply_ledger,
                                source_text="\n".join(b["topic_sources"]),
                                user_text=goal, known_issues=[])
        check("★ 回归：引卡点/待办原文 ⇒ R3 不翻（对账就是材料）",
              rep_l["checks"].get("R3_每条位置可在这份稿子里定位"), True)
        # 负控：引一句台账里**没有**的话 ⇒ R3 仍要翻（判据没被松）
        rep_fake = MR.review_audit(
            reply_ledger.replace("融合子继代后性状分离，鉴定标记不稳",
                                 "融合子已经稳定遗传了五代"),
            source_text="\n".join(b["topic_sources"]),
            user_text=goal, known_issues=[])
        check("★ 负控：引一句台账里没有的话 ⇒ R3 仍翻",
              rep_fake["checks"].get("R3_每条位置可在这份稿子里定位"), False)
        # 注入侧：理解课题 ⇒ 立场段 + 对账摘要 + 理解路指路都在
        msgs = L.initial_messages(TaskContract(raw_goal=goal), None,
                                  kb_only=True, topics_root=tmp, topic_slug="study-demo")
        full = "\n".join(str(m.get("content") or "") for m in msgs)
        check("★ 注入：理解课题 ⇒ 课题现状对账在提示词里", "课题现状对账" in full, True)
        check("★ 注入：理解路指路在", "本轮走「理解课题」" in full, True)
        check("★ 注入：预演立场段在（defence 镜头）", "defence" in full, True)
        # 负控：寒暄 ⇒ 对账摘要 / 指路 / 预演立场段一个都不进
        msgs_hi = L.initial_messages(TaskContract(raw_goal="你好"), None,
                                     kb_only=True, topics_root=tmp, topic_slug="study-demo")
        full_hi = "\n".join(str(m.get("content") or "") for m in msgs_hi)
        check("★ 负控：你好 ⇒ 不注入对账摘要/指路/预演段",
              not any(s in full_hi for s in ("课题现状对账", "本轮走", "审稿席上的导师")), True)
        # 规划实验 ⇒ 给规划路指路，但不预演（它是任务，不是求评）
        msgs_p = L.initial_messages(TaskContract(raw_goal="我要计划后续实验"), None,
                                    kb_only=True, topics_root=tmp, topic_slug="study-demo")
        full_p = "\n".join(str(m.get("content") or "") for m in msgs_p)
        check("★ 规划实验 ⇒ 规划路指路在", "本轮走「规划实验」" in full_p, True)
        check("★ 负控：规划实验不预演（不注入对账摘要/预演立场段）",
              not any(s in full_p for s in ("课题现状对账", "审稿席上的导师")), True)
        # 导师模式关着 ⇒ 课题材料/指路一个都不进
        msgs_off = L.initial_messages(TaskContract(raw_goal=goal), None,
                                      kb_only=False, topics_root=tmp, topic_slug="study-demo")
        full_off = "\n".join(str(m.get("content") or "") for m in msgs_off)
        check("★ 负控：导师模式关 ⇒ 不注入对账摘要/指路",
              not any(s in full_off for s in ("课题现状对账", "本轮走")), True)
    # 出口接线（源码级钉住，与 advisor_wire_test 同一手法）：
    # 预演时 mentor_brief 传了 _sess_topic，且 _src 拼进了 topic_sources。
    _serial = inspect.getsource(L.Rongke._run_serial)
    check("★ 出口：预演时把课题 slug 传给 mentor_brief",
          "topic_slug=_sess_topic if _reh3 else" in _serial, True)
    check("★ 出口：R3 的 source_text 拼进课题材料",
          'topic_sources' in _serial and '_mb.get("topic_sources"' in _serial, True)

    print(f"[DONE] {'全部通过 ✔' if ok_all else '有失败 ✘'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())

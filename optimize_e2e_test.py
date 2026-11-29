# -*- coding: utf-8 -*-
"""端到端验收：三大核心能力的前后端深度优化。
1. 一次成稿与微调：体例自动规范化、工作区微调写盘、lint 重算、session.json 同步。
2. 实验计划接收、随访排期、进度追踪、分项目存档：plan/experiment/progress + /api/lab/plan + /api/lab。
3. 导师指导、深度理解课题、报告诊断与导师档案：mentor_review 路由/findings + /api/advisor + /api/topic/outline + raise/resolve_blocker。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="_opt_e2e_"))
os.environ["RONGKE_DATA"] = str(TMP)

import rongke.lab as L                                       # noqa: E402
import rongke.mentor_review as MR                            # noqa: E402
import rongke.outline as OL                                  # noqa: E402
import rongke.topic as T                                     # noqa: E402
import rongke.web.server as S                                # noqa: E402
from rongke import advisor as AD                             # noqa: E402

OK = BAD = 0


def ck(cond: bool, label: str, detail: str = "") -> None:
    global OK, BAD
    b = bool(cond)
    OK += b
    BAD += (not b)
    print(f"  [{'PASS' if b else 'FAIL'}] {label}" + (f" ({detail})" if not b and detail else ""))


S.Manager.boot = lambda self: None                           # type: ignore[method-assign]
M = S.Manager()
httpd = S.Server(("127.0.0.1", 0), S.Handler)
httpd.mgr = M                                                # type: ignore[attr-defined]
PORT = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE = f"http://127.0.0.1:{PORT}"


def jget(path: str):
    try:
        with OPENER.open(BASE + path, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")


def jpost(path: str, obj: dict):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(obj).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with OPENER.open(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")


try:
    # ══ 1. 一次成稿与微调（/api/draft/normalize + /api/draft/save）══════════
    print("\n── 1. 一次成稿与微调闭环 ──")
    rid = "20261119-draft1"
    rdir = S.ws_dir() / rid
    rdir.mkdir(parents=True, exist_ok=True)
    raw_draft = (
        "# 虫草原生质体融合研究进展\n\n"
        "**摘要**：本文综述虫草菌原生质体融合的最新进展。\n"
        "**关键词**：冬虫夏草；原生质体融合；菌株选育；发酵；腺苷\n\n"
        "## 0 引言\n\n"
        "原生质体融合是育种的重要手段 [1]。\n\n"
        "## 1 方法与进展\n\n"
        "研究显示温度调控可改善菌丝生长 [1]。\n\n"
        "## 参考文献\n\n"
        "[1] 张三等. 虫草菌融合研究. 菌物学报, 2024.〔库·kb12345678〕\n"
    )
    (rdir / "review_draft.md").write_text(raw_draft, encoding="utf-8", newline="\n")
    (rdir / "session.json").write_text(json.dumps({
        "id": rid, "goal": "生成初稿", "done": True,
        "result": {"success": True, "draft": raw_draft, "run_id": rid},
    }, ensure_ascii=False), encoding="utf-8", newline="\n")

    st, d = jpost("/api/draft/normalize", {"id": rid})
    ck(st == 200 and d.get("ok"), "POST /api/draft/normalize → 200 ok")
    ck(d.get("changed") is True, "检测到体例问题并完成规范化")
    ck("## 引言" in d.get("draft", "") and "## 0 引言" not in d.get("draft", ""), "零号引言已规范为 ## 引言")
    ck("〔库·" not in d.get("draft", ""), "参考文献内部库标注已移除")
    ck(d.get("format_check", {}).get("hard") == 0, "规范化后硬体例错误归零")

    # 人工微调写盘 + session.json 同步 + 重算 lint
    edited = d["draft"].replace("研究显示温度调控可改善菌丝生长", "定量数据显示 23℃ 培养下融合子生物量达 2.17 g/100mL")
    st, d2 = jpost("/api/draft/save", {"id": rid, "text": edited})
    ck(st == 200 and d2.get("verified") is True, "POST /api/draft/save 写盘并读回核验")
    ck("2.17 g/100mL" in (rdir / "review_draft.md").read_text(encoding="utf-8"), "磁盘文件真已更新")
    snap_after = json.loads((rdir / "session.json").read_text(encoding="utf-8"))
    ck("2.17 g/100mL" in snap_after["result"]["draft"], "session.json result.draft 同步更新")
    ck(isinstance(snap_after["result"].get("lint"), dict), "session.json 同步重算了写作体检 lint")

    # 负控
    st, _ = jpost("/api/draft/save", {"id": "../evil", "text": "x"})
    ck(st == 400, "负控：越界 run id → 400")
    st, _ = jpost("/api/draft/save", {"id": rid, "path": "../../secret.txt", "text": "x"})
    ck(st == 404, "负控：工作区外 path → 404")

    # ══ 2. 实验计划接收、随访排期、进度追踪、分项目存档 ══════════════════════
    print("\n── 2. 实验计划、排期与项目进度追踪 ──")
    T.ensure_topic("proj-a", title="冬虫夏草融合育种", question="如何提升融合子得率？", root=TMP / "topics")
    T.ensure_topic("proj-b", title="第二课题对照", question="温度对产率影响？", root=TMP / "topics")
    T.set_current("proj-a", root=TMP / "topics")

    plan_text = (
        "# 第一阶段筛选计划\n"
        "目标：筛选高产融合子并完成身份验证\n"
        "## 阶段一：核相鉴定\n"
        "1. 亲本菌丝 DAPI 阳性对照染色（预计 2 天，关键）\n"
        "2. 融合子抗性平板初筛（Day 3-5）\n"
        "## 阶段二：发酵测定\n"
        "3. 摇瓶液体发酵与菌粉得率测定（预计 4 天）\n"
    )
    st, pv = jpost("/api/lab/plan", {"action": "parse", "raw_text": plan_text, "start_date": "2026-11-10"})
    ck(st == 200 and pv.get("ok"), "POST /api/lab/plan parse 预览 → 200")
    ck(len(pv.get("parsed", {}).get("steps", [])) == 3, "解析出 3 个实验步骤")

    st, imp = jpost("/api/lab/plan", {
        "slug": "proj-a", "raw_text": plan_text,
        "start_date": "2026-11-10", "auto_schedule": True,
    })
    ck(st == 200 and imp.get("ok") and imp.get("verified"), "POST /api/lab/plan 入账并读回核验")
    ck(len(imp.get("experiments", [])) == 3, "创建了 3 条 experiment")
    ck(len(imp.get("todos", [])) == 3, "自动排定了 3 条跟进 todo")

    # 更新进度与改期
    e1 = imp["experiments"][0]["id"]
    st, pr = jpost("/api/lab", {
        "slug": "proj-a", "kind": "progress", "id": e1,
        "progress": 60, "status": "running",
        "next_follow_up": "2026-11-28", "note": "已完成固定，待镜检拍照",
    })
    ck(st == 200 and pr.get("verified"), "POST /api/lab kind=progress 更新进度 → 200 verified")

    e2 = imp["experiments"][1]["id"]
    st, cl = jpost("/api/lab", {"slug": "proj-a", "kind": "close", "id": e2, "how": "初筛完成"})
    ck(st == 200 and cl.get("verified"), "POST /api/lab kind=close 完成实验 → 200 verified")

    st, lab_a = jget("/api/lab?slug=proj-a")
    ck(st == 200 and "progress" in lab_a and "projects" in lab_a, "GET /api/lab 返回 progress 与 projects")
    prog_a = lab_a["progress"]
    ck(prog_a["counts"]["experiments_total"] == 3, "proj-a 共 3 个实验")
    ck(prog_a["counts"]["experiments_done"] == 1, "proj-a 已完成 1 个实验")
    ck(prog_a["overall_progress_pct"] > 0, f"proj-a 总进度 > 0（实测 {prog_a['overall_progress_pct']}%）")

    # 分项目隔离校验
    st, lab_b = jget("/api/lab?slug=proj-b")
    ck(lab_b["progress"]["counts"]["experiments_total"] == 0, "项目隔离：proj-b 实验数仍为 0")
    proj_map = {p["slug"]: p for p in lab_a["projects"]}
    ck("proj-a" in proj_map and "proj-b" in proj_map, "projects 汇总列出全部课题")
    ck(proj_map["proj-a"]["overall_progress_pct"] > proj_map["proj-b"]["overall_progress_pct"],
       "跨项目进度对比真实反映各自状态")

    # 负控
    st, _ = jpost("/api/lab", {"slug": "proj-a", "kind": "progress", "id": "E999", "progress": 50})
    ck(st == 400, "负控：对不存在的实验更新进度 → 400")

    # ══ 3. 导师指导、深度理解课题、报告诊断与导师档案 ══════════════════════
    print("\n── 3. 导师模式、导师档案与报告诊断 ──")
    ck("导师指导项目" in MR.topic_route_text("请作为导师指导推进当前项目瓶颈"),
       "指导项目意图命中 _GUIDE_ROUTE")
    ck("理解课题" in MR.topic_route_text("帮我深入理解课题核心逻辑"),
       "深入理解课题意图命中 _STUDY_ROUTE")
    ck(MR.topic_route_text("你好") == "", "负控：寒暄不注入指导路线")

    # 导师档案读写 POST + GET /api/advisor
    st, adv_res = jpost("/api/advisor", {
        "slug": "prof-li", "name": "李教授", "mode": "academic_ideal",
        "layers": {
            "method_core": "- 先做阳性对照再调参数。source=user",
            "academic": "- 没有 n>=3 的对照数据不许下定量结论。source=user",
            "persona": "- 组会必先问对照设在哪里。source=user",
            "playbook": "- 最小可交付必须有一张带统计学检验的对比图。source=user",
        },
    })
    ck(st == 200 and adv_res.get("verified") is True, "POST /api/advisor 创建导师档案 → verified=True")
    st, adv_get = jget("/api/advisor?slug=prof-li")
    ck(st == 200 and "layer_texts" in adv_get and "先做阳性对照" in adv_get["layer_texts"]["method_core"],
       "GET /api/advisor 返回完整 layer_texts")

    # 大纲与卡点闭环
    OL.save(
        "proj-a", title="开题大纲", question="如何提升融合子得率？",
        sections=[{"id": "s1", "title": "1 引言", "kind": "intro",
                   "needs": [{"kind": "text", "what": "文献综述", "status": "missing"}]}],
        experiments=[{"id": "exp1", "title": "融合筛选", "feeds": ["s1"]}],
        root=TMP / "topics",
    )
    st, ol_res = jget("/api/topic/outline?slug=proj-a")
    ck(st == 200 and ol_res.get("exists") is True and "开题大纲" in ol_res.get("md", ""),
       "GET /api/topic/outline 返回大纲与对账结果")

    st, blk = jpost("/api/topic", {
        "action": "raise_blocker", "slug": "proj-a",
        "what": "DAPI 染色背景过亮", "where": "实验记录 E01",
    })
    ck(st == 200 and blk.get("verified") is True, "POST /api/topic raise_blocker 成功")
    st, blk2 = jpost("/api/topic", {
        "action": "resolve_blocker", "slug": "proj-a",
        "id": blk["id"], "how": "改用 5 ug/mL 并增设洗片步骤",
    })
    ck(st == 200 and blk2.get("verified") is True, "POST /api/topic resolve_blocker 成功")

    print()
    print(f"=== {OK} 项 / {BAD} 失败 ===")
    if BAD:
        sys.exit(1)
    print("全部通过 ✔")
finally:
    try:
        httpd.shutdown()
    except Exception:
        pass
    shutil.rmtree(TMP, ignore_errors=True)

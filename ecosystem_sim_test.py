# -*- coding: utf-8 -*-
"""端到端真实用户全生态模拟测试：三条研究员核心旅程（正控 + 负控，全隔离）。

1. Journey 1 — 课题立项、三份活文档（PLAN/READING/EVIDENCE）、开题大纲与大纲→实验台同步（含幂等）。
2. Journey 2 — 实验计划导入、进度推进、方法版本迭代、专利线索、96孔板脏数据质控（键值对 + 8×12 网格 + 欠采样负控）。
3. Journey 3 — 导师档案充分度与版本回滚、360° 课题生态驾驶舱、一次成稿体例规范化与微调写盘。

严格隔离：全部数据落入 `tempfile.TemporaryDirectory()` 下的 `RONGKE_DATA`，结束后恢复环境变量并清理，
同时校验真实 `topics/` 与 `runs/` 目录指纹未发生任何改动。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def tree_fingerprint(base: Path) -> str:
    h = hashlib.sha256()
    if not base.exists():
        return "absent"
    for p in sorted(base.rglob("*")):
        rel = str(p.relative_to(base))
        if p.is_dir():
            h.update(("D " + rel + "\n").encode("utf-8"))
        else:
            st = p.stat()
            h.update(("F %s %d %d\n" % (rel, st.st_size, int(st.st_mtime))).encode("utf-8"))
            try:
                h.update(p.read_bytes())
            except OSError:
                h.update(b"<unreadable>")
    return h.hexdigest()


def shallow_snapshot(base: Path) -> list[tuple[str, int]]:
    if not base.exists():
        return []
    return sorted((p.name, p.stat().st_mtime_ns) for p in base.iterdir())


REAL_TOPICS = ROOT / "topics"
REAL_RUNS = ROOT / "runs"
REAL_HOME_RONGKE = Path.home() / ".rongke"
REAL_TOPICS_BEFORE = tree_fingerprint(REAL_TOPICS)
REAL_RUNS_BEFORE = shallow_snapshot(REAL_RUNS)
REAL_HOME_BEFORE = tree_fingerprint(REAL_HOME_RONGKE)

_PREV_RONGKE_DATA = os.environ.get("RONGKE_DATA")
_TMP_DIR = tempfile.TemporaryDirectory(prefix="_eco_sim_")
TMP = Path(_TMP_DIR.name)
os.environ["RONGKE_DATA"] = str(TMP)

import rongke.topic as T                                       # noqa: E402
import rongke.web.server as S                                # noqa: E402

if not str(T.topics_root().resolve()).startswith(str(TMP.resolve())):
    raise SystemExit(f"[FATAL] 临时 topics_root 未生效：{T.topics_root()}")
if not str(S.ws_dir().resolve()).startswith(str(TMP.resolve())):
    raise SystemExit(f"[FATAL] 临时 runs_dir 未生效：{S.ws_dir()}")

OK = BAD = 0
FAILS: list[str] = []


def ck(cond: bool, label: str, detail: str = "") -> None:
    global OK, BAD
    b = bool(cond)
    if b:
        OK += 1
        print(f"  [PASS] {label}")
    else:
        BAD += 1
        msg = f"{label}" + (f" ({detail})" if detail else "")
        FAILS.append(msg)
        print(f"  [FAIL] {msg}")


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
        BASE + path,
        data=json.dumps(obj, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with OPENER.open(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")


try:
    # ══ 0. 空数据根前置探测 ══════════════════════════════════════════════════
    print("\n── 0. 空课题根探测（no_topic） ──")
    st, m0 = jget("/api/methods")
    ck(st == 200 and m0.get("no_topic") is True and m0.get("methods") == [],
       "空根 GET /api/methods → 200 no_topic=True", f"st={st} d={m0}")
    st, e0 = jget("/api/topic/ecosystem")
    ck(st == 200 and e0.get("no_topic") is True and e0.get("next_steps") == [],
       "空根 GET /api/topic/ecosystem → 200 no_topic=True", f"st={st} d={e0}")

    # ══ Journey 1: Topic Setup, Live Docs, Outline & Outline→Lab Sync ═════════
    print("\n── Journey 1. 课题建立、三份活文档、开题大纲与大纲→实验台同步 ──")
    slug = "cordyceps-sim"
    st, tc = jpost("/api/topic", {
        "action": "create",
        "slug": slug,
        "title": "冬虫夏草原生质体融合与高产选育",
        "question": "双亲原生质体融合能否提升虫草素/腺苷产率并保持传代稳定性？",
    })
    ck(st == 200 and tc.get("ok") is True and (T.topics_root() / slug / "topic.json").is_file(),
       "POST /api/topic action=create 成功建课题并落盘 topic.json", f"st={st} d={tc}")

    st, p_doc = jpost("/api/topic", {
        "action": "doc",
        "slug": slug,
        "doc": "plan",
        "mode": "overwrite",
        "text": "# 研究计划\n\n## 第一阶段\n- 原生质体制备与两段变温酶解筛选\n- 96孔板高通量复筛质控\n",
    })
    ck(st == 200 and p_doc.get("verified") is True,
       "POST /api/topic doc=plan mode=overwrite → verified=True", f"st={st} d={p_doc}")

    st, r_doc1 = jpost("/api/topic", {
        "action": "doc",
        "slug": slug,
        "doc": "reading",
        "mode": "append",
        "text": "- 〔库·kb101 p.4〕溶壁酶传统单段酶解条件：1% 溶壁酶，0.6M KCl，30℃。",
    })
    st2, r_doc2 = jpost("/api/topic", {
        "action": "doc",
        "slug": slug,
        "doc": "reading",
        "mode": "append",
        "text": "- 〔库·kb102 p.12〕Z' > 0.5 与 SSMD > 3 作为 96 孔板筛选通过门槛。",
    })
    ck(st == 200 and r_doc1.get("verified") is True and st2 == 200 and r_doc2.get("verified") is True,
       "POST /api/topic doc=reading 两次 append 均 verified=True")

    st, e_doc = jpost("/api/topic", {
        "action": "doc",
        "slug": slug,
        "doc": "evidence",
        "mode": "append",
        "text": "- 证据1：亲本A单独再生率对照缺失，需在开题前补齐〔待测〕。",
    })
    ck(st == 200 and e_doc.get("verified") is True,
       "POST /api/topic doc=evidence mode=append → verified=True")

    st, g_plan = jget(f"/api/topic/doc?slug={slug}&doc=plan")
    ck(st == 200 and "两段变温酶解筛选" in g_plan.get("text", ""),
       "GET /api/topic/doc 读回 PLAN.md 覆写内容")
    st, g_read = jget(f"/api/topic/doc?slug={slug}&doc=reading")
    ck(st == 200 and "kb101 p.4" in g_read.get("text", "") and "kb102 p.12" in g_read.get("text", ""),
       "GET /api/topic/doc 读回 READING.md 两次追加均保留")
    st, g_evid = jget(f"/api/topic/doc?slug={slug}&doc=evidence")
    ck(st == 200 and "亲本A单独再生率对照缺失" in g_evid.get("text", ""),
       "GET /api/topic/doc 读回 EVIDENCE.md 追加内容")

    # 活文档负控
    st_bad_mode, _ = jpost("/api/topic", {
        "action": "doc", "slug": slug, "doc": "plan", "mode": "truncate", "text": "x",
    })
    ck(st_bad_mode == 400, "负控：doc 非法 mode → 400", f"st={st_bad_mode}")
    st_ghost_doc, _ = jpost("/api/topic", {
        "action": "doc", "slug": "ghost-topic", "doc": "plan", "mode": "overwrite", "text": "x",
    })
    ck(st_ghost_doc == 404, "负控：doc 不存在课题 → 404", f"st={st_ghost_doc}")

    # 开题大纲保存与对账
    st, ol_res = jpost("/api/topic/outline", {
        "action": "save",
        "slug": slug,
        "title": "冬虫夏草原生质体融合开题大纲",
        "question": "双亲原生质体融合能否提升产率？",
        "thesis": "两段变温溶壁酶法制备原生质体可使融合再生率稳定提升。",
        "sections": [
            {
                "id": "s1",
                "title": "1 引言与文献基础",
                "kind": "intro",
                "needs": [{"kind": "text", "what": "原生质体融合亲本背景与文献综述", "status": "missing"}],
            },
            {
                "id": "s2",
                "title": "2 结果一：融合子筛选得率",
                "kind": "result",
                "needs": [{"kind": "table", "what": "各处理组融合率与再生率对照表", "unit": "%", "status": "missing"}],
            },
        ],
        "experiments": [
            {
                "id": "e1",
                "title": "文献梳理与亲本基线核对",
                "status": "planned",
                "feeds": ["s1"],
                "method": "文献对比 + 亲本对照",
                "controls": "亲本A/B单菌株",
                "n": "3",
                "days": 5,
            },
        ],
    })
    ck(st == 200 and ol_res.get("ok") is True and ol_res.get("verified") is True,
       "POST /api/topic/outline action=save → 200 verified=True", f"st={st} d={ol_res}")
    starved = (ol_res.get("reconcile") or {}).get("starved", [])
    ck(len(starved) == 1 and starved[0].get("section") == "s2",
       "大纲对账精确识别 1 条缺数据需求 (s2)", f"starved={starved}")

    # 负控：feeds 指向不存在节
    st_bad_ol, _ = jpost("/api/topic/outline", {
        "action": "save",
        "slug": slug,
        "title": "坏大纲",
        "sections": [{"id": "s1", "title": "节1", "kind": "intro", "needs": []}],
        "experiments": [{"id": "e1", "title": "实验1", "feeds": ["ghost_sec"]}],
    })
    ck(st_bad_ol == 400, "负控：outline feeds 指向不存在节 → 400", f"st={st_bad_ol}")

    # 大纲推入实验台待办 + 实验同步
    st, p2l = jpost("/api/topic/outline", {
        "action": "plan_to_lab",
        "slug": slug,
        "sync_experiments": True,
    })
    ck(st == 200 and p2l.get("ok") is True and p2l.get("total_added") == 1,
       "POST /api/topic/outline plan_to_lab 新增 1 条 OL-* 待办", f"st={st} d={p2l}")
    ck(p2l.get("experiments_synced") == 1,
       "plan_to_lab 同时同步 1 条大纲实验到实验台", f"d={p2l}")

    st, lab_after_ol = jget(f"/api/lab?slug={slug}")
    todos_ol = (lab_after_ol.get("state") or {}).get("todos") or {}
    exps_ol = (lab_after_ol.get("state") or {}).get("experiments") or {}
    ck(st == 200 and any(tid.startswith("OL-") and "融合率" in (tv.get("what") or "") for tid, tv in todos_ol.items()),
       "GET /api/lab 存在 OL-* 大纲缺口待办", f"todos={todos_ol}")
    ck("e1" in exps_ol and "e1" in (T.topics_root() / slug / "LAB.jsonl").read_text(encoding="utf-8"),
       "大纲实验 e1 已落盘 LAB.jsonl 并在 GET /api/lab 可见", f"exps={list(exps_ol)}")
    ck(len((lab_after_ol.get("state") or {}).get("measures") or []) == 0,
       "红线核验：plan_to_lab 未凭空制造任何 measure 定量记录")

    # 幂等性校验
    st, p2l_again = jpost("/api/topic/outline", {
        "action": "plan_to_lab",
        "slug": slug,
        "sync_experiments": True,
    })
    ck(st == 200 and p2l_again.get("total_added") == 0 and p2l_again.get("experiments_synced") == 0,
       "幂等校验：重复运行 plan_to_lab → total_added == 0 且 experiments_synced == 0",
       f"d={p2l_again}")

    # ══ Journey 2: Experimental Plan, Methods, Patent Leads & 96-Well QC ═════
    print("\n── Journey 2. 实验计划、方法迭代、专利线索与 96 孔板质控 ──")
    plan_txt = (
        "# 原生质体两段变温筛选计划\n"
        "目标：验证 2.06% 溶壁酶 + 两段变温对融合率的影响\n"
        "1. 亲本菌丝固定与 DAPI 阳性对照（预计 2 天，关键）\n"
        "2. 两段变温酶解原生质体制备与 96 孔板复筛（Day 3-6）\n"
    )
    st, imp = jpost("/api/lab/plan", {
        "slug": slug,
        "raw_text": plan_txt,
        "start_date": "2026-11-15",
        "auto_schedule": True,
    })
    ck(st == 200 and imp.get("ok") is True and imp.get("verified") is True
       and len(imp.get("experiments", [])) == 2 and len(imp.get("todos", [])) == 2,
       "POST /api/lab/plan 导入 2 条实验步骤并排期 2 条 todo", f"st={st} d={imp}")

    exp_id = imp["experiments"][0]["id"]
    st, pr = jpost("/api/lab", {
        "slug": slug,
        "kind": "progress",
        "id": exp_id,
        "progress": 75,
        "status": "running",
        "next_follow_up": "2026-12-01",
        "note": "阳性对照视野清晰，待批量复筛",
    })
    ck(st == 200 and pr.get("verified") is True,
       "POST /api/lab kind=progress 更新实验进度 → verified=True", f"st={st} d={pr}")
    st, lab_prog_check = jget(f"/api/lab?slug={slug}")
    ck(st == 200
       and (lab_prog_check.get("state", {}).get("experiments", {}).get(exp_id, {}).get("progress") == 75)
       and (lab_prog_check.get("progress", {}).get("overall_progress_pct", 0) > 0),
       "GET /api/lab 反映更新后的 75% 实验进度")

    # 方法台账：新建改编方法 v1
    st, m_v1 = jpost("/api/methods", {
        "slug": slug,
        "kind": "method",
        "id": "two-step-lysis",
        "title": "两段变温溶壁酶酶解",
        "origin": "adapted",
        "differs_from": ["kb:doc101"],
        "what_changed": "溶壁酶从 1% 调到 2.06%，单段改两段变温",
        "params": [
            {"name": "溶壁酶浓度", "value": "2.06%", "src": "user"},
            {"name": "缓冲液", "value": "0.6M KCl", "src": "kb:doc101 p.4"},
        ],
        "steps": ["28℃ 预酶解 30 min", "22℃ 温和酶解 90 min"],
        "pitfalls": ["超过 2.5 h 原生质体易破裂"],
    })
    ck(st == 200 and m_v1.get("ok") is True and m_v1.get("verified") is True,
       "POST /api/methods kind=method 创建改编方法 → 200 verified=True", f"st={st} d={m_v1}")

    # 新增 v2
    st, m_v2 = jpost("/api/methods", {
        "slug": slug,
        "kind": "version",
        "id": "two-step-lysis",
        "version": 2,
        "what_changed": "第二段降至 20℃ 提高再生率至 38%",
        "params": [
            {"name": "溶壁酶浓度", "value": "2.06%", "src": "user"},
            {"name": "二段温度", "value": "20℃", "src": "design"},
            {"name": "缓冲液", "value": "0.6M KCl", "src": "kb:doc101 p.4"},
        ],
    })
    ck(st == 200 and m_v2.get("ok") is True and m_v2.get("verified") is True,
       "POST /api/methods kind=version 新增 v2 → 200 verified=True", f"st={st} d={m_v2}")

    # 实操观察
    st, m_obs = jpost("/api/methods", {
        "slug": slug,
        "kind": "observe",
        "id": "two-step-lysis",
        "version": "2",
        "worked": True,
        "text": "原生质体产量达 4.2e7/mL，碎片显著减少",
    })
    ck(st == 200 and m_obs.get("ok") is True and m_obs.get("verified") is True,
       "POST /api/methods kind=observe 记录实操成功 → 200 verified=True", f"st={st} d={m_obs}")

    # 登记专利线索（未填 first_public → verdict=check_first）
    st, m_pat = jpost("/api/methods", {
        "slug": slug,
        "kind": "patent",
        "id": "two-step-lysis",
        "disclosed_at": "2026-11-19",
        "claims_basis": ["两段变温酶解"],
    })
    ck(st == 200 and m_pat.get("ok") is True and m_pat.get("verified") is True,
       "POST /api/methods kind=patent 登记专利线索 → 200 verified=True", f"st={st} d={m_pat}")

    # GET /api/methods 全字段核验
    st, m_get = jget(f"/api/methods?slug={slug}")
    m_items = m_get.get("methods") or []
    ck(st == 200 and m_get.get("ok") is True and len(m_items) == 1,
       "GET /api/methods 返回已登记方法列表", f"st={st} len={len(m_items)}")
    m0_item = m_items[0] if m_items else {}
    pv = m0_item.get("patent_view") or {}
    ck(len(m0_item.get("versions", [])) == 2 and (m0_item.get("latest") or {}).get("version") == 2,
       "方法版本链完整（v1 + v2，latest=v2）", f"vers={m0_item.get('versions')}")
    ck(pv.get("verdict") == "check_first" and len(pv.get("own_params", [])) == 2 and len(pv.get("kb_params", [])) == 1,
       "patent_view 精确算出 verdict=check_first、own_params=2、kb_params=1", f"pv={pv}")
    md_text = m_get.get("md", "")
    ck("两段变温溶壁酶酶解" in md_text and "### v1" in md_text and "### v2" in md_text and "✔" in md_text
       and (T.topics_root() / slug / "METHODS.md").is_file(),
       "METHODS.md 渲染并落盘包含 v1/v2 与 ✔ 观察标记")

    # 方法台账负控
    st_no_src, d_no_src = jpost("/api/methods", {
        "slug": slug, "kind": "method", "id": "bad-nosrc", "title": "缺出处方法", "origin": "own",
        "params": [{"name": "酶浓度", "value": "2.0%"}],
    })
    ck(st_no_src == 400 and d_no_src.get("ok") is False,
       "负控：POST /api/methods 缺 src → 400", f"st={st_no_src} d={d_no_src}")
    st_bad_src, d_bad_src = jpost("/api/methods", {
        "slug": slug, "kind": "method", "id": "bad-srcre", "title": "非法出处", "origin": "own",
        "params": [{"name": "酶浓度", "value": "2.0%", "src": "我印象里文献说的"}],
    })
    ck(st_bad_src == 400 and d_bad_src.get("ok") is False,
       "负控：POST /api/methods 非法 SRC_RE → 400", f"st={st_bad_src} d={d_bad_src}")
    st_dup_ver, _ = jpost("/api/methods", {
        "slug": slug, "kind": "version", "id": "two-step-lysis", "version": 2,
        "params": [{"name": "溶壁酶浓度", "value": "2.1%", "src": "user"}],
    })
    ck(st_dup_ver == 400, "负控：版本号 v2 复用 → 400", f"st={st_dup_ver}")
    st_no_diff, _ = jpost("/api/methods", {
        "slug": slug, "kind": "method", "id": "bad-nodiff", "title": "没写改动", "origin": "adapted",
        "differs_from": ["kb:doc101"],
    })
    ck(st_no_diff == 400, "负控：differs_from 非空但缺 what_changed → 400", f"st={st_no_diff}")
    st_m_ghost, _ = jget("/api/methods?slug=ghost-topic")
    ck(st_m_ghost == 404, "负控：GET /api/methods 不存在课题 → 404", f"st={st_m_ghost}")

    _orig_busy = M.busy
    M.busy = lambda: "任务正在运行"                           # type: ignore[method-assign]
    try:
        st_m_busy, _ = jpost("/api/methods", {
            "slug": slug, "kind": "method", "id": "busy-skip", "title": "忙时拒写", "origin": "own",
        })
        ck(st_m_busy == 409, "负控：任务运行中 POST /api/methods → 409", f"st={st_m_busy}")
    finally:
        M.busy = _orig_busy                                  # type: ignore[method-assign]

    # 96 孔板质控：脏数据键值对 + record_to_lab=True
    dirty_wells = (
        "A1=1.234 A2=1.198 A3=nan A4=1.241 A5=1.205 A6=1.219 "
        "H1=0.102 H2=<0.05 H3=0.099 H4=ND H5=0.105 H6=0.098 "
        "B1=0.412 B2=0.988 B3=0.135 B4=0.764"
    )
    st, pl_res = jpost("/api/lab/plate", {
        "slug": slug,
        "wells": dirty_wells,
        "high": "A1-A6",
        "low": "H1-H6",
        "min_controls": 4,
        "record_to_lab": True,
        "batch": "B01",
        "strain": "F01",
    })
    rep_pl = pl_res.get("report") or {}
    ck(st == 200 and pl_res.get("ok") is True and (rep_pl.get("assay") or {}).get("zprime", 0) > 0.5,
       "POST /api/lab/plate 脏读板数据质控 → 200 且 Z' > 0.5", f"st={st} d={pl_res}")
    ck("A3" in (rep_pl.get("missing") or []),
       "nan 归入 missing 桶（不静默进均值）", f"missing={rep_pl.get('missing')}")
    ck(sorted(rep_pl.get("censored") or []) == ["H2", "H4"],
       "ND 与 <0.05 归入 censored 桶（与 missing 严格分开）", f"censored={rep_pl.get('censored')}")
    ck((pl_res.get("lab_event") or {}).get("verified") is True,
       "record_to_lab=True 写入 LAB.jsonl 并读回 verified=True", f"lab_event={pl_res.get('lab_event')}")
    st, lab_after_plate = jget(f"/api/lab?slug={slug}")
    ck(any("[板内质控]" in (ev.get("text") or "") for ev in lab_after_plate.get("timeline", [])),
       "GET /api/lab timeline 读到 [板内质控] 观察记录")

    # 8×12 网格字符串输入
    grid_rows = []
    for r_idx in range(8):
        row_vals = []
        for c_idx in range(12):
            if r_idx == 0:
                row_vals.append(f"{1.20 + 0.004 * c_idx:.3f}")
            elif r_idx == 7:
                row_vals.append(f"{0.10 + 0.001 * c_idx:.3f}")
            elif r_idx == 2 and c_idx == 3:
                row_vals.append("nan")
            elif r_idx == 3 and c_idx == 4:
                row_vals.append("ND")
            else:
                row_vals.append(f"{0.55 + 0.01 * r_idx:.3f}")
        grid_rows.append("\t".join(row_vals))
    grid_str = "\n".join(grid_rows)
    st, pl_grid = jpost("/api/lab/plate", {
        "slug": slug,
        "wells": grid_str,
        "high": "A1-A6",
        "low": "H1-H6",
        "min_controls": 4,
        "record_to_lab": False,
    })
    ck(st == 200 and pl_grid.get("wells_parsed") == 96
       and (pl_grid.get("report", {}).get("assay", {}).get("zprime") or 0) > 0.5
       and pl_grid.get("lab_event") is None,
       "8×12 网格粘贴解析 96 孔成功，Z' > 0.5，且 record_to_lab=False 不写台账",
       f"st={st} parsed={pl_grid.get('wells_parsed')}")

    # 负控：对照孔不足 + 空数据
    st, pl_under = jpost("/api/lab/plate", {
        "slug": slug,
        "wells": "A1=1.22 A2=1.24 H1=0.10 H2=0.11 H3=0.09 H4=0.10",
        "high": "A1-A2",
        "low": "H1-H4",
        "min_controls": 4,
        "record_to_lab": False,
    })
    ck(st == 200 and "没过" in pl_under.get("summary", "") and "板质控通过" not in pl_under.get("summary", ""),
       "负控：min_controls=4 但仅 2 个阳性对照孔 → summary 明确判定「没过」",
       f"summary={pl_under.get('summary')}")
    st_empty_pl, _ = jpost("/api/lab/plate", {"slug": slug, "wells": ""})
    ck(st_empty_pl == 400, "负控：空孔板数据 → 400", f"st={st_empty_pl}")

    # ══ Journey 3: Advisor Sufficiency/Rollback, Ecosystem & Draft Save ═══════
    print("\n── Journey 3. 导师档案充分度与回滚、360° 生态驾驶舱、一次成稿微调 ──")
    adv_slug = "prof-chen"
    st, adv1 = jpost("/api/advisor", {
        "slug": adv_slug,
        "name": "陈教授",
        "mode": "academic_ideal",
        "sufficiency": 85,
        "layers": {
            "method_core": "- 必须包含双亲对照。",
            "academic": "- 没有 n>=3 不下结论。",
            "persona": "- 组会必先问批内质控 Z'。",
            "playbook": "- 保底交一版完整筛选数据表。",
        },
    })
    ck(st == 200 and adv1.get("ok") is True and adv1.get("verified") is True and adv1.get("version") == "v1",
       "POST /api/advisor 创建 v1 → 200 verified=True", f"st={st} d={adv1}")
    ck((adv1.get("audit") or {}).get("sufficiency") == 85 and adv1.get("complete") is True,
       "sufficiency=85 正确落盘，且自动补全 source=user 通过四层完整性审计",
       f"audit={adv1.get('audit')}")

    st, adv2 = jpost("/api/advisor", {
        "slug": adv_slug,
        "name": "陈教授",
        "mode": "graduation_first",
        "sufficiency": 92,
        "layers": {
            "persona": "- 第二版追加：问清楚温度梯度边界。",
        },
    })
    ck(st == 200 and adv2.get("version") == "v2",
       "POST /api/advisor 更新 v2 → version=v2", f"st={st} d={adv2}")

    st, adv_get = jget(f"/api/advisor?slug={adv_slug}")
    vers = adv_get.get("versions") or []
    ck(st == 200 and adv_get.get("sufficiency") == 92 and any(v.get("version") == "v1" for v in vers),
       "GET /api/advisor 返回 sufficiency=92 与 versions 快照列表 (含 v1)", f"vers={vers}")

    st, rb = jpost("/api/advisor", {
        "action": "rollback",
        "slug": adv_slug,
        "version": "v1",
    })
    ck(st == 200 and rb.get("ok") is True,
       "POST /api/advisor action=rollback 回滚至 v1 → 200 ok", f"st={st} d={rb}")
    st, adv_after_rb = jget(f"/api/advisor?slug={adv_slug}")
    ck(st == 200 and adv_after_rb.get("sufficiency") == 85
       and adv_after_rb.get("mode") == "academic_ideal"
       and "组会必先问批内质控" in (adv_after_rb.get("layer_texts") or {}).get("persona", "")
       and "第二版追加" not in (adv_after_rb.get("layer_texts") or {}).get("persona", ""),
       "回滚后 GET /api/advisor 恢复 v1 内容、mode 与 sufficiency=85")

    st_bad_rb, _ = jpost("/api/advisor", {
        "action": "rollback", "slug": adv_slug, "version": "v999",
    })
    ck(st_bad_rb == 400, "负控：回滚不存在版本 v999 → 400", f"st={st_bad_rb}")

    # 360° 课题生态驾驶舱
    st, eco = jget(f"/api/topic/ecosystem?slug={slug}")
    ck(st == 200 and eco.get("ok") is True and eco.get("no_topic") is False and eco.get("slug") == slug,
       "GET /api/topic/ecosystem 返回 200 与正确 slug", f"st={st} d={eco}")
    ck(all(k in eco for k in ("topic", "outline", "lab", "methods", "advisor", "next_steps")),
       "ecosystem 响应包含 topic / outline / lab / methods / advisor / next_steps 全六块")
    eco_docs = (eco.get("topic") or {}).get("docs") or {}
    ck(all(eco_docs.get(k) is True for k in ("plan", "reading", "evidence")),
       "ecosystem.topic.docs 准确反映三份活文档均存在")
    eco_ol = eco.get("outline") or {}
    ck(eco_ol.get("exists") is True and eco_ol.get("starved_count") == 1,
       "ecosystem.outline 准确反映大纲存在且 starved_count=1", f"eco_ol={eco_ol}")
    eco_lab = eco.get("lab") or {}
    ck((eco_lab.get("counts") or {}).get("experiments_total") == 3
       and eco_lab.get("observes") == 1
       and (eco_lab.get("overall_progress_pct") or 0) > 0,
       "ecosystem.lab 准确聚合 3 个实验（大纲1+计划2）、1 条板内质控观察与非零总进度", f"eco_lab={eco_lab}")
    eco_m = eco.get("methods") or {}
    ck(eco_m.get("count") == 1
       and any(p.get("verdict") == "check_first" for p in (eco_m.get("patent_views") or [])),
       "ecosystem.methods 准确反映 1 个方法与 check_first 专利状态", f"eco_m={eco_m}")
    eco_ns = eco.get("next_steps") or []
    ns_actions = {x.get("action") for x in eco_ns}
    ck("plan_to_lab" in ns_actions and "open_methods" in ns_actions,
       "ecosystem.next_steps 给出大纲缺口同步与专利缺口补全建议", f"next_steps={eco_ns}")
    eco_adv_blob = json.dumps(eco.get("advisor"), ensure_ascii=False)
    ck(adv_slug in eco_adv_blob, "ecosystem.advisor 包含已保存的导师 prof-chen")

    st_eco_ghost, _ = jget("/api/topic/ecosystem?slug=ghost-topic")
    ck(st_eco_ghost == 404, "负控：GET /api/topic/ecosystem 不存在课题 → 404", f"st={st_eco_ghost}")

    # 一次成稿规范化与微调写盘
    rid = "20261119-ecosim1"
    rdir = S.ws_dir() / rid
    rdir.mkdir(parents=True, exist_ok=True)
    raw_draft = (
        "# 冬虫夏草原生质体融合研究进展\n\n"
        "**摘要**：本文系统综述虫草菌原生质体融合工艺优化。\n"
        "**关键词**：冬虫夏草；原生质体融合；溶壁酶；变温酶解；再生率\n\n"
        "## 0 引言\n\n"
        "原生质体融合是菌株选育的关键路线 [1]。\n\n"
        "## 1 两段变温酶解工艺\n\n"
        "两段变温策略改善了原生质体完整度 [1]。\n\n"
        "## 参考文献\n\n"
        "说明：以下条目取自本地文献库\n"
        "[1] 李四等. 虫草原生质体制备. 菌物学报, 2025.〔库·doc101〕\n"
    )
    (rdir / "review_draft.md").write_text(raw_draft, encoding="utf-8", newline="\n")
    (rdir / "session.json").write_text(json.dumps({
        "id": rid, "goal": "生成综述初稿", "done": True,
        "result": {"success": True, "draft": raw_draft, "run_id": rid},
    }, ensure_ascii=False), encoding="utf-8", newline="\n")

    st, dn = jpost("/api/draft/normalize", {"id": rid})
    ck(st == 200 and dn.get("ok") is True and dn.get("changed") is True,
       "POST /api/draft/normalize 规范化成功且 changed=True", f"st={st} d={dn}")
    ck("## 引言" in dn.get("draft", "") and "## 0 引言" not in dn.get("draft", "")
       and "〔库·" not in dn.get("draft", "")
       and (dn.get("format_check") or {}).get("hard") == 0,
       "零号引言、内部库标注与过程说明均清除，hard 体例错误归零")

    edited_draft = dn["draft"].replace(
        "两段变温策略改善了原生质体完整度",
        "两段变温溶壁酶（2.06%）使融合率提升至 38.4%",
    )
    st, ds = jpost("/api/draft/save", {"id": rid, "text": edited_draft})
    ck(st == 200 and ds.get("ok") is True and ds.get("verified") is True,
       "POST /api/draft/save 微调写盘并读回 verified=True", f"st={st} d={ds}")
    ck("38.4%" in (rdir / "review_draft.md").read_text(encoding="utf-8"),
       "工作区 review_draft.md 磁盘内容已真实更新")
    snap = json.loads((rdir / "session.json").read_text(encoding="utf-8"))
    ck("38.4%" in (snap.get("result") or {}).get("draft", "")
       and isinstance((snap.get("result") or {}).get("lint"), dict),
       "session.json result.draft 同步更新且重算 lint")

    st_bad_rid, _ = jpost("/api/draft/save", {"id": "../evil", "text": "x"})
    ck(st_bad_rid == 400, "负控：draft/save 非法 run id → 400", f"st={st_bad_rid}")
    st_bad_path, _ = jpost("/api/draft/save", {"id": rid, "path": "../../secret.txt", "text": "x"})
    ck(st_bad_path == 404, "负控：draft/save 越界 path → 404", f"st={st_bad_path}")

    # ═════════════════════════════════════════════════════════
    # Journey 4. 实验方案体检 + 方法版本 Diff + 跨台账导师把关 + 证据/交接闭环
    # ═════════════════════════════════════════════════════════
    print("\n── Journey 4. 全生态闭环（方案严谨性 / 版本Diff / 跨台账导师 / 交接与整改）──")
    from rongke import advisor as _ADV, lab as _LAB, methods as _MET, mentor_review as _MR  # noqa: E402
    from rongke.builtin_tools import _make_topic_tools  # noqa: E402
    from rongke.contract import TaskContract  # noqa: E402
    from rongke.loop import initial_messages  # noqa: E402

    # 4a) 结构化实验计划解析与严谨性体检（正/负控成对）
    rigor_txt = (
        "1. 阳性与阴性对照标定（Day 1-2；对照：空白缓冲液 + 野生型阳性对照；n=3；方法：two-step-lysis@v2；判据：CV <= 15%）\n"
        "2. 缺对照且低重复步骤（Day 3-4；n=1；方法：two-step-lysis@v1）"
    )
    st, parsed_res = jpost("/api/lab/plan", {"action": "parse", "slug": slug, "raw_text": rigor_txt})
    p_steps = (parsed_res.get("parsed") or {}).get("steps") or []
    p_audit = parsed_res.get("plan_audit") or {}
    ck(st == 200 and len(p_steps) == 2
       and "阳性对照" in str(p_steps[0].get("controls") or "")
       and p_steps[0].get("replicates") == 3
       and p_steps[0].get("method_id") == "two-step-lysis"
       and p_steps[0].get("method_version") == 2,
       "POST /api/lab/plan parse 准确抽取对照 / replicates / method_id@vN / 判据", f"steps={p_steps}")
    pa_codes = {i.get("code") for i in (p_audit.get("issues") or [])}
    ck({"missing_controls", "underpowered_replicates", "method_unbound_or_outdated"} <= pa_codes,
       "负控预检：缺对照 / n=1 / 指向旧版 v1 (< v2) 全部被精准揪出", f"codes={pa_codes}")

    # 纯正控：全要素齐备（对照 + n>=3 + 最新版方法 + 有效依赖）→ 无对照/重复/方法版本缺口
    st_good, imp_good = jpost("/api/lab", {
        "slug": slug, "kind": "experiment", "id": "E-RIGOR-OK",
        "title": "标准化酶解对照验证",
        "controls": "野生型亲本阳性对照 + 缓冲液阴性对照",
        "n": "n=3", "method_id": "two-step-lysis", "method_version": 2,
        "feeds": ["s1"], "acceptance": "CV <= 15%",
    })
    ck(st_good == 200 and imp_good.get("verified") is True
       and (imp_good.get("event") or {}).get("replicates") == 3,
       "POST /api/lab 结构化 experiment 写入并解析 replicates=3", f"d={imp_good}")

    # 4b) 方法版本 Diff（先写 v3 使缓冲液 src 从 kb 变为 user、二段温度改为 18.5℃）与专利守卫
    st_v3, m_v3 = jpost("/api/methods", {
        "slug": slug, "kind": "version", "id": "two-step-lysis", "version": 3,
        "what_changed": "二段温度降至 18.5℃ 并提高 KCl 渗透压至 0.7M",
        "params": [
            {"name": "溶壁酶浓度", "value": "2.06%", "src": "user"},
            {"name": "二段温度", "value": "18.5℃", "src": "design"},
            {"name": "缓冲液", "value": "0.7M KCl", "src": "user"},
        ],
    })
    ck(st_v3 == 200 and m_v3.get("verified") is True, "POST /api/methods 新增 v3 → 200 verified=True")
    st, mget = jget(f"/api/methods?slug={slug}")
    m_item = next((x for x in (mget.get("methods") or []) if x.get("id") == "two-step-lysis"), {})
    vdiff = m_item.get("version_diff") or {}
    ck(st == 200 and vdiff.get("has_diff") is True
       and any(pd.get("name") == "二段温度" and pd.get("status") == "changed" for pd in (vdiff.get("param_diffs") or []))
       and any(pd.get("name") == "缓冲液" and pd.get("src_shifted") is True for pd in (vdiff.get("param_diffs") or [])),
       "GET /api/methods 附带 v2→v3 参数差异对比及 src 出处变更标记", f"vdiff={vdiff}")
    pat_alerts = mget.get("patent_alerts") or []
    ck(any(a.get("code") == "patent_novelty_unprotected" and a.get("id") == "two-step-lysis" for a in pat_alerts),
       "GET /api/methods 触发 first_public 尚未填写的专利新颖性预警", f"alerts={pat_alerts}")

    # 4c) 导师跨台账硬伤核查 + 多层实证红线合流
    _LAB.record(slug, "strain", code="T-PH9", species="H. sinensis", role="candidate", placeholder=True)
    _LAB.record(slug, "observe", code="T-PH9", growth="fast", text="看起来长得比亲本快")
    bad_manuscript = (
        "# 摘要\n\n"
        "## 材料与方法\n"
        "二段温度控制在 20℃ 酶解处理菌丝体，确保原生质体活性。\n\n"
        "## 结果\n"
        "菌株 T-PH9 的菌丝生长速率显著提高了 38.4%（p < 0.05）。\n"
    )
    l_issues = _MR.cross_ledger_issues(bad_manuscript, slug, source_name="draft.md")
    l_kinds = {x.get("kind") for x in l_issues}
    ck({"qual_as_quant", "placeholder_code", "method_param_drift", "patent_unprotected"} <= l_kinds,
       "cross_ledger_issues 跨台账精准揪出：定性冒充定量 / 占位株号 / 旧版参数漂移 / 未填公开日投稿风险",
       f"kinds={l_kinds} issues={l_issues}")

    # advisor 跨层实证红线合流（默认关闭 vs 显式开启）
    adv_single = _ADV.context_text(adv_slug, goal="明天组会预演")
    adv_multi = _ADV.context_text(adv_slug, goal="明天组会预演", include_other_redlines=True)
    ck("必须包含双亲对照" not in adv_single and "必须包含双亲对照" in adv_multi,
       "advisor.context_text 默认严守单层隔离；开启 include_other_redlines=True 时融入其余层实证红线",
       f"multi={adv_multi[:260]}")

    # initial_messages 在递交长稿评审时真的把跨台账疑点送进提示词（且寒暄依然不触发）
    ws_dir = Path(_TMP_DIR.name) / "ws_mentor_probe"
    ws_dir.mkdir(parents=True, exist_ok=True)
    (ws_dir / "draft.md").write_text(bad_manuscript, encoding="utf-8")
    msgs_rev = initial_messages(
        TaskContract(raw_goal="请审查工作区里的 draft.md，指出潜在问题"),
        ws_dir, kb_only=True, topic_slug=slug, advisor_slug=adv_slug,
    )
    full_rev = "\n".join(str(m.get("content") or "") for m in msgs_rev)
    ck("20℃" in full_rev and "T-PH9" in full_rev and "必须包含双亲对照" in full_rev,
       "initial_messages 综合评审真的注入了跨台账疑点（旧版参数/占位株号）与导师多层红线",
       f"len={len(full_rev)}")
    msgs_hi = initial_messages(
        TaskContract(raw_goal="你好"), None, kb_only=True, topic_slug=slug, advisor_slug=adv_slug,
    )
    full_hi = "\n".join(str(m.get("content") or "") for m in msgs_hi)
    ck(_MR.STANCE_NAME not in full_hi and "20℃" not in full_hi,
       "负控：寒暄「你好」绝不注入跨台账疑点或立场段")

    # 4d) 生态同步证据 + 下游数据包 + 导师发现一键幂等落地
    _LAB.record(slug, "measure", code="S01", metric="growth_rate", value=2.45, unit="mm/d", n=3, method="平板测量")
    st, sync_res = jpost("/api/topic/ecosystem", {"action": "sync_evidence", "slug": slug})
    ck(st == 200 and sync_res.get("verified") is True,
       "POST /api/topic/ecosystem sync_evidence 落盘并读回 verified=True", f"d={sync_res}")
    st, ev_doc = jget(f"/api/topic/doc?slug={slug}&doc=evidence")
    ev_txt = ev_doc.get("text") or ""
    ck("2.45" in ev_txt and "two-step-lysis" in ev_txt and "18.5℃" in ev_txt and "亲本A单独再生率对照缺失" in ev_txt,
       "EVIDENCE.md 同时保留原追加证据且注入 LAB.jsonl 定量均值与 METHODS.jsonl 最新参数", f"len={len(ev_txt)}")
    # 再次同步幂等：原同步块替换而非翻倍重复
    jpost("/api/topic/ecosystem", {"action": "sync_evidence", "slug": slug})
    _, ev_doc2 = jget(f"/api/topic/doc?slug={slug}&doc=evidence")
    ck(ev_doc2.get("text", "").count("RONGKE_LAB_EVIDENCE_SYNC_START") == 1,
       "幂等：多次 sync_evidence 原地更新同步块，不重复堆积")

    st_h, h_ms = jpost("/api/topic/ecosystem", {"action": "handoff", "slug": slug, "target": "manuscript", "advisor": adv_slug})
    st_g, h_gm = jpost("/api/topic/ecosystem", {"action": "handoff", "slug": slug, "target": "group_meeting", "advisor": adv_slug})
    ck(st_h == 200 and "2.45" in (h_ms.get("pack") or {}).get("md", "") and "first_public" in (h_ms.get("pack") or {}).get("md", ""),
       "handoff(manuscript) 包含定量汇总、方法参数与投稿前专利警告")
    ck(st_g == 200 and "2.45" in (h_gm.get("pack") or {}).get("md", "") and "批内质控" in (h_gm.get("pack") or {}).get("md", ""),
       "handoff(group_meeting) 包含实验进展、实测数据与陈教授追问靶点")

    sample_review = (
        "【导师评审】\n判定：NOT_READY\n审查面：numbers, methodology\n最要紧的一条：占位株号不可当正式株号。\n"
        "[P1] 占位编号 T-PH9 未标明为临时株号\n"
        "  镜头：numbers\n  位置：第 6 行\n  证据：台账中 placeholder=True\n"
        "  为什么重要：答辩会被当成已命名菌株\n  怎么改：替换为真实株号并更新台账\n"
        "  复核办法：重新跑跨台账核查\n  未核实：无\n"
    )
    st_ap, ap1 = jpost("/api/topic/ecosystem", {"action": "apply_findings", "slug": slug, "review_text": sample_review})
    ck(st_ap == 200 and ap1.get("verified") is True
       and len(ap1.get("blockers_added") or []) == 1
       and len(ap1.get("todos_added") or []) == 1,
       "apply_findings 将导师 [P1] 写入 1 条卡点 + 1 条实验整改待办", f"ap1={ap1}")
    st_ap2, ap2 = jpost("/api/topic/ecosystem", {"action": "apply_findings", "slug": slug, "review_text": sample_review})
    ck(st_ap2 == 200 and len(ap2.get("blockers_added") or []) == 0 and len(ap2.get("todos_added") or []) == 0,
       "幂等：重复 apply_findings 跳过已落盘卡点与待办，不重复污染台账", f"ap2={ap2}")

    # 4e) AI 工具面 topic_ecosystem 正/负控核验
    tf = _make_topic_tools()
    eco_t = json.loads(tf["topic_ecosystem"](action="diagnose", slug=slug))
    ck(eco_t.get("ok") is True and "readiness" in eco_t and "manuscript" in eco_t["readiness"],
       "AI 工具 topic_ecosystem(action='diagnose') 正常返回三大就绪度")
    raised_missing_slug = False
    try:
        tf["topic_ecosystem"](action="sync_evidence")
    except RuntimeError as e:
        raised_missing_slug = "显式传 slug" in str(e)
    ck(raised_missing_slug, "负控：AI 工具写盘 action 未显式传 slug 时按纪律抛 RuntimeError")

finally:
    try:
        httpd.shutdown()
        httpd.server_close()
    except Exception:
        pass
    try:
        _TMP_DIR.cleanup()
    except Exception:
        pass
    if _PREV_RONGKE_DATA is None:
        os.environ.pop("RONGKE_DATA", None)
    else:
        os.environ["RONGKE_DATA"] = _PREV_RONGKE_DATA

print("\n── 隔离核验：真实 topics/、runs/ 与 ~/.rongke 未被触碰 ──")
ck(tree_fingerprint(REAL_TOPICS) == REAL_TOPICS_BEFORE, "真实 topics/ 目录指纹完全未变")
ck(shallow_snapshot(REAL_RUNS) == REAL_RUNS_BEFORE, "真实 runs/ 目录快照完全未变")
ck(tree_fingerprint(REAL_HOME_RONGKE) == REAL_HOME_BEFORE, "真实 ~/.rongke 目录指纹完全未变")

print()
print(f"=== {OK} 项通过 / {BAD} 项失败（共 {OK + BAD} 项）===")
if FAILS:
    for f in FAILS:
        print(f"  ✘ {f}")
    sys.exit(1)
print("全部通过 ✔")
sys.exit(0)

# -*- coding: utf-8 -*-
"""全生态联动协调器：大纲 ↔ 实验计划与台账 ↔ 方法与专利 ↔ 证据表 ↔ 导师把关 ↔ 下游交付。

本模块是纯确定性协调层，**不复制第二套存储**，全部读取与写入走各领域单源模块：
  - `topic.py`（课题 / BLOCKERS.jsonl / EVIDENCE.md）
  - `outline.py`（outline.json / reconcile）
  - `lab.py`（LAB.jsonl / audit_plan / LAB.csv）
  - `methods.py`（METHODS.jsonl / diff_versions / patent_guard）
  - `advisor.py`（导师四层档案）
  - `mentor_review.py`（解析导师结构化评审条目）
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from statistics import mean, stdev

from . import advisor as _A
from . import lab as _L
from . import methods as _M
from . import outline as _O
from . import topic as _T

_SYNC_START = "<!-- RONGKE_LAB_EVIDENCE_SYNC_START -->"
_SYNC_END = "<!-- RONGKE_LAB_EVIDENCE_SYNC_END -->"


def _norm_txt(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip()).lower()


def diagnose_ecosystem(slug: str, root=None, advisor_slug: str = "") -> dict:
    """汇总当前课题的 360° 生态状态、三大里程碑就绪度与下一步动作清单。"""
    s = str(slug or "").strip()
    if not s or _T.read_topic(s, root=root) is None:
        raise ValueError(f"课题不存在：{s!r}")

    t_view = _T.status_view(s, root=root)
    ol = _O.load(s, root=root)
    ol_rep = _O.reconcile(s, root=root)
    lab_prog = _L.project_progress(s, root=root)
    lab_st = _L.state(s, root=root)
    plan_audit = _L.audit_plan(s, root=root)
    m_st = _M.state(s, root=root)
    p_views = [_M.patent_view(s, mid, root=root) for mid in sorted(m_st["methods"])]
    stage = str(t_view.get("stage") or "ideate")
    patent_alerts = _M.patent_guard(s, stage=stage, root=root)
    adv_list = _A.list_all(root=root)

    lab_counts = lab_prog.get("counts") or {}
    n_overdue = int(lab_counts.get("overdue_total") or 0)
    n_today = len((lab_prog.get("schedule") or {}).get("today") or [])
    open_blockers = int(t_view.get("open_total") or 0)
    n_measures = len(lab_st.get("measures") or [])
    n_observes = len(lab_st.get("observes") or [])
    n_exps = int(lab_counts.get("experiments_total") or 0)
    n_exps_done = int(lab_counts.get("experiments_done") or 0)
    docs_map = t_view.get("docs") or {}

    # ── 三大科研节点就绪度（全部基于真实台账复算）──
    # 1) 开做实验就绪度
    exp_blockers: list[str] = []
    if ol is None:
        exp_blockers.append("尚未建开题大纲（无法核对实验到底供哪一节）")
    elif ol_rep.get("starved"):
        exp_blockers.append(f"大纲还有 {len(ol_rep['starved'])} 项需求缺实验供应")
    if not n_exps:
        exp_blockers.append("实验台还没有实验步骤（需导入实验计划或同步大纲实验）")
    elif plan_audit.get("p0_count", 0) or plan_audit.get("p1_count", 0):
        exp_blockers.append(
            f"实验方案体检存在 {plan_audit.get('p0_count', 0)} 个 P0 与 "
            f"{plan_audit.get('p1_count', 0)} 个 P1 缺口（对照/重复 n/依赖）"
        )
    exp_score = int(plan_audit["score"]) if plan_audit.get("score") is not None else 35
    if ol is None:
        exp_score = max(0, exp_score - 20)
    if not n_exps:
        exp_score = min(exp_score, 40)
    exp_ready = bool(n_exps and not exp_blockers)

    # 2) 组会 / 答辩就绪度
    gm_blockers: list[str] = []
    if n_observes > 0 and n_measures == 0:
        gm_blockers.append(f"只有 {n_observes} 条定性观察、0 条定量测量（「没数据」会被当场问住）")
    elif n_measures == 0 and n_exps == 0:
        gm_blockers.append("尚未产生任何定量测量与实验进展记录")
    if n_overdue > 0:
        gm_blockers.append(f"有 {n_overdue} 项逾期跟进实验/待办未更新状态")
    if open_blockers > 0:
        gm_blockers.append(f"存在 {open_blockers} 条未闭环研究卡点")
    if any(i.get("code") == "plate_qc_alert" for i in (plan_audit.get("issues") or [])):
        gm_blockers.append("最近一次孔板质控未通过（需重测过线后再汇报）")
    gm_score = 100
    if n_measures == 0:
        gm_score -= 35
    gm_score -= min(25, n_overdue * 12)
    gm_score -= min(25, open_blockers * 10)
    if any(i.get("code") == "plate_qc_alert" for i in (plan_audit.get("issues") or [])):
        gm_score -= 20
    gm_score = max(0, gm_score)

    # 3) 论文写作 / 投稿就绪度
    ms_blockers: list[str] = []
    if ol is None:
        ms_blockers.append("尚未建开题大纲")
    elif ol_rep.get("starved"):
        ms_blockers.append(f"大纲尚有 {len(ol_rep['starved'])} 节缺数据")
    if n_measures == 0:
        ms_blockers.append("实验台定量测量为 0，不能支撑结果段与图表")
    if not docs_map.get("evidence") and (n_measures > 0 or n_exps_done > 0):
        ms_blockers.append("EVIDENCE.md 尚未创建或尚未同步实验台账实测证据")
    high_pat = [a for a in patent_alerts if a.get("code") == "patent_novelty_unprotected"]
    if high_pat:
        ms_blockers.append(
            f"有 {len(high_pat)} 项自研方法尚未填写首次公开日（first_public），投稿前须评估专利新颖性"
        )
    ms_score = 100
    if ol is None or ol_rep.get("starved"):
        ms_score -= 25
    if n_measures == 0:
        ms_score -= 35
    if not docs_map.get("evidence"):
        ms_score -= 15
    if high_pat:
        ms_score -= 20
    ms_score = max(0, ms_score)

    readiness = {
        "experiment": {
            "label": "开做实验就绪度", "score": exp_score,
            "ok": exp_ready, "blockers": exp_blockers,
        },
        "group_meeting": {
            "label": "组会答辩就绪度", "score": gm_score,
            "ok": not gm_blockers, "blockers": gm_blockers,
        },
        "manuscript": {
            "label": "写作投稿就绪度", "score": ms_score,
            "ok": not ms_blockers, "blockers": ms_blockers,
        },
    }

    # ── 按真实优先级排出生态联动动作 ──
    next_steps: list[dict[str, str]] = []
    if ol is None:
        next_steps.append({
            "kind": "outline", "priority": "high", "action": "edit_outline",
            "text": "尚未建立结构化开题大纲，建议新建大纲并绑定章节数据需求与供数实验",
        })
    elif ol_rep.get("starved"):
        next_steps.append({
            "kind": "outline", "priority": "high", "action": "plan_to_lab",
            "text": f"开题大纲有 {len(ol_rep['starved'])} 项数据需求缺少实验供应，建议一键推入实验台待办",
        })
    if plan_audit.get("exists") and not plan_audit.get("ready"):
        next_steps.append({
            "kind": "lab", "priority": "high", "action": "audit_plan",
            "text": f"实验方案体检 {plan_audit['score']}/100：存在 {plan_audit['p0_count']} 个 P0、"
                    f"{plan_audit['p1_count']} 个 P1 缺口（对照/重复 n/依赖），建议先在实验台补齐",
        })
    if n_overdue > 0 or n_today > 0:
        next_steps.append({
            "kind": "lab", "priority": "high" if n_overdue > 0 else "medium", "action": "open_lab",
            "text": f"实验台有 {n_overdue} 项已逾期、{n_today} 项今日到期跟进，建议前往实验台处理",
        })
    if high_pat:
        next_steps.append({
            "kind": "methods",
            "priority": "high" if stage in ("execute", "submission") else "medium",
            "action": "open_methods",
            "text": high_pat[0]["message"],
        })
    elif any(pv.get("verdict") == "check_first" for pv in p_views):
        next_steps.append({
            "kind": "methods", "priority": "medium", "action": "open_methods",
            "text": "部分实验方法已有自研参数但专利线索存在缺口（如 first_public/定量范围），建议补齐",
        })
    if open_blockers > 0:
        next_steps.append({
            "kind": "blocker", "priority": "high", "action": "open_blockers",
            "text": f"当前有 {open_blockers} 条未闭环研究卡点，建议优先排查并闭环",
        })
    if n_measures > 0 and not docs_map.get("evidence"):
        next_steps.append({
            "kind": "evidence", "priority": "medium", "action": "sync_evidence",
            "text": f"实验台已记 {n_measures} 条定量测量，建议一键同步到 EVIDENCE.md 证据表",
        })
    if not docs_map.get("plan"):
        next_steps.append({
            "kind": "doc", "priority": "low", "action": "open_plan",
            "text": "尚未创建研究计划（PLAN.md），建议编写并核验落盘",
        })

    return {
        "ok": True,
        "slug": s,
        "no_topic": False,
        "topic": {
            "slug": s,
            "title": t_view.get("title") or s,
            "question": t_view.get("question") or "",
            "stage": stage,
            "next_step": t_view.get("next_step") or "",
            "docs": docs_map,
            "doc_index": t_view.get("doc_index") or [],
            "library_count": len(t_view.get("library") or []),
            "open_blockers": open_blockers,
            "blockers_total": int(t_view.get("blockers_total") or 0),
        },
        "outline": {
            "exists": ol is not None,
            "title": (ol or {}).get("title", ""),
            "sections": len((ol or {}).get("sections") or []),
            "experiments": len((ol or {}).get("experiments") or []),
            "ok": bool(ol_rep.get("ok")) if ol is not None else False,
            "starved_count": len(ol_rep.get("starved") or []),
            "starved": ol_rep.get("starved") or [],
            "orphan_experiments": ol_rep.get("orphan_experiments") or [],
            "unverified": ol_rep.get("unverified") or [],
            "blocked_feeders": ol_rep.get("blocked_feeders") or [],
            "reconcile": ol_rep,
        },
        "lab": {
            "overall_progress_pct": lab_prog.get("overall_progress_pct", 0),
            "counts": lab_counts,
            "overdue": n_overdue,
            "today": n_today,
            "strains": len(lab_st.get("strains") or {}),
            "batches": len(lab_st.get("batches") or {}),
            "measures": n_measures,
            "observes": n_observes,
            "n_events": int(lab_st.get("n_events") or 0),
        },
        "plan_audit": plan_audit,
        "methods": {
            "count": len(m_st.get("methods") or {}),
            "n_retracted": int(m_st.get("n_retracted") or 0),
            "ids": sorted((m_st.get("methods") or {}).keys()),
            "patent_views": p_views,
            "worth_asking": sum(1 for pv in p_views if pv.get("verdict") == "worth_asking"),
            "check_first": sum(1 for pv in p_views if pv.get("verdict") == "check_first"),
            "published": sum(1 for pv in p_views if pv.get("verdict") == "published"),
        },
        "patent_alerts": patent_alerts,
        "advisor": {
            "count": len(adv_list),
            "advisors": adv_list,
            "selected": advisor_slug,
        },
        "readiness": readiness,
        "next_steps": next_steps,
    }


def _aggregate_measures(lab_st: dict) -> list[dict]:
    """把有效定量测量按 (指标, 菌株/对象, 单位) 聚合，保留 seq 溯源与重复数。"""
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for m in lab_st.get("measures") or []:
        key = (
            str(m.get("metric") or ""),
            str(m.get("code") or ""),
            str(m.get("unit") or ""),
        )
        groups.setdefault(key, []).append(m)
    rows: list[dict] = []
    for (metric, code, unit), items in sorted(groups.items()):
        vals = [float(x["value"]) for x in items if isinstance(x.get("value"), (int, float))]
        if not vals:
            continue
        avg = mean(vals)
        sd_val = None
        if len(vals) >= 2:
            sd_val = stdev(vals)
        elif items[-1].get("sd") is not None:
            sd_val = items[-1].get("sd")
        rep_n = sum(int(x.get("n") or 1) for x in items)
        seqs = [f"#{x['seq']}" for x in items if x.get("seq")]
        rows.append({
            "metric": metric, "code": code, "unit": unit,
            "mean": round(avg, 4), "sd": round(float(sd_val), 4) if sd_val is not None else None,
            "n": rep_n, "records": len(items),
            "seqs": ",".join(seqs[-5:]),
            "method": str(items[-1].get("method") or ""),
        })
    return rows


def render_evidence_sync_block(slug: str, root=None) -> tuple[str, dict]:
    """生成要写入 EVIDENCE.md 的实测证据与方法溯源块（带起止锚标记，保留用户手写节）。"""
    lab_st = _L.state(slug, root=root)
    m_st = _M.state(slug, root=root)
    ol_rep = _O.reconcile(slug, root=root)
    agg = _aggregate_measures(lab_st)

    lines = [
        _SYNC_START,
        "## 实验台账与方法台账自动对账证据表（单源同步，原手写段落已保留）",
        "",
        f"> 数据来源：`topics/{slug}/LAB.jsonl`（定量 {len(lab_st.get('measures') or [])} 条、"
        f"定性 {len(lab_st.get('observes') or [])} 条）＋ `METHODS.jsonl`（方法 {len(m_st.get('methods') or {})} 项）",
        "",
        "### 1. 定量测量汇总表（禁止用定性观察替代数字）",
        "",
    ]
    if agg:
        lines += [
            "| 对象/株号 | 指标 | 均值 ± SD | 单位 | 总 n | 测法 | 台账溯源 |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in agg:
            val_txt = f"{r['mean']:g}" + (f" ± {r['sd']:g}" if r["sd"] is not None else "")
            lines.append(
                f"| {r['code']} | {r['metric']} | {val_txt} | {r['unit'] or '—'} | "
                f"{r['n']} | {r['method'] or '—'} | `LAB.jsonl {r['seqs']}` |"
            )
    else:
        lines.append("- （尚无定量测量：目前只有定性观察，写论文/答辩不得使用定量结论。）")
    lines.append("")

    exps = list((lab_st.get("experiments") or {}).values())
    if exps:
        lines += ["### 2. 实验执行与对照设计留痕", ""]
        for ex in sorted(exps, key=lambda x: str(x.get("id") or "")):
            mref = f"{ex['method_id']}@v{ex.get('method_version', '?')}" if ex.get("method_id") else (ex.get("method") or "—")
            lines.append(
                f"- `{ex['id']}` **{ex.get('title','')}**（{ex.get('status','planned')}, {ex.get('progress',0)}%）："
                f"对照 `{ex.get('controls') or '未设'}` · n `{ex.get('n') or '未标'}` · 方法 `{mref}`"
            )
        lines.append("")

    if m_st.get("methods"):
        lines += ["### 3. 已固定方法版本与参数出处（写 Materials & Methods 唯一依据）", ""]
        for mid in sorted(m_st["methods"]):
            m = m_st["methods"][mid]
            ver = m.get("latest") or {}
            ps = "；".join(f"{p['name']}={p['value']} [{p['src']}]" for p in (ver.get("params") or [])[:8])
            lines.append(f"- `{mid}` **{m.get('title','')}**（v{ver.get('version', 1)}, {m.get('origin')}）：{ps or '无参数'}")
        lines.append("")

    if ol_rep.get("sections"):
        lines += [
            "### 4. 大纲数据需求对账现状",
            f"- 已覆盖需求数：{ol_rep.get('needs', 0)} · 缺实验供应：{len(ol_rep.get('starved') or [])} · "
            f"台账未核实：{len(ol_rep.get('unverified') or [])}",
            "",
        ]
    lines.append(_SYNC_END)
    return "\n".join(lines), {"n_measures": len(lab_st.get("measures") or []), "n_agg": len(agg), "n_methods": len(m_st.get("methods") or {})}


def sync_lab_to_evidence(slug: str, root=None) -> dict:
    """将实验台账定量数据、方法版本参数与大纲对账同步入 EVIDENCE.md，保留原有手写段落。"""
    s = str(slug or "").strip()
    if not s or _T.read_topic(s, root=root) is None:
        raise ValueError(f"课题不存在：{s!r}")
    block, stats = render_evidence_sync_block(s, root=root)
    cur = _T.read_doc(s, "evidence", offset=0, limit=_T.DOC_WINDOW_MAX, root=root)
    old_text = str(cur.get("text") or "")
    if _SYNC_START in old_text and _SYNC_END in old_text:
        pattern = re.compile(re.escape(_SYNC_START) + r".*?" + re.escape(_SYNC_END), re.S)
        new_text = pattern.sub(lambda _: block, old_text, count=1)
    elif old_text.strip():
        new_text = old_text.rstrip() + "\n\n" + block + "\n"
    else:
        new_text = f"# 证据表 · {s}\n\n" + block + "\n"

    w = _T.write_doc(s, "evidence", new_text, mode="overwrite", root=root)
    return {
        "ok": bool(w.get("ok")),
        "verified": bool(w.get("verified")),
        "slug": s,
        "doc": "evidence",
        "chars": w.get("chars", len(new_text)),
        "md": block,
        **stats,
    }


def compile_handoff_pack(slug: str, target: str = "manuscript", root=None,
                         advisor_slug: str = "", write_dir: "Path | str | None" = None) -> dict:
    """把课题四账合一，编译为下游专用数据包（论文写作 / 组会汇报 / 机制图 / 证据同步）。"""
    s = str(slug or "").strip()
    tgt = str(target or "manuscript").strip().lower()
    if tgt not in ("manuscript", "group_meeting", "diagram", "evidence"):
        raise ValueError(f"不支持的 target：{target!r}（只支持 manuscript / group_meeting / diagram / evidence）")
    if tgt == "evidence":
        res = sync_lab_to_evidence(s, root=root)
        return {"ok": res["ok"], "verified": res["verified"], "target": "evidence", "slug": s,
                "title": f"{s} · 证据同步", "md": res["md"], "prompt": "", "preset": "",
                "files_written": ["EVIDENCE.md"]}

    eco = diagnose_ecosystem(s, root=root, advisor_slug=advisor_slug)
    lab_st = _L.state(s, root=root)
    m_st = _M.state(s, root=root)
    ol = _O.load(s, root=root) or {}
    ol_rep = eco["outline"]["reconcile"]
    blockers = _T.open_blockers(s, root=root)
    agg = _aggregate_measures(lab_st)
    csv_txt = _L.render_csv(s, root=root)
    t_meta = eco["topic"]
    pa = eco["plan_audit"]
    pat_alerts = eco["patent_alerts"]

    L: list[str] = []
    if tgt == "manuscript":
        title = f"{t_meta['title']} · 论文方法与实测数据包"
        L += [f"# {title}", "", f"- 课题：`{s}` ｜ 研究问题：{t_meta['question'] or '—'}",
              f"- 写作就绪度：{eco['readiness']['manuscript']['score']}/100", ""]
        if ol.get("thesis"):
            L += [f"**核心论点**：{ol['thesis']}", ""]
        if ol.get("sections"):
            L += ["## 一、论文结构与供数状态（严谨遵循大纲，缺数节不许编造）", ""]
            starved_secs = {x["section"] for x in (ol_rep.get("starved") or [])}
            for sec in ol["sections"]:
                flag = " ⚠️缺实验供数（禁填假结论）" if sec["id"] in starved_secs else ""
                L.append(f"- `{sec['id']}` {sec.get('title','')}{flag}")
            L.append("")
        L += ["## 二、Materials & Methods 可核参数（严禁修改参数数值与 src 出处）", ""]
        if m_st.get("methods"):
            for mid in sorted(m_st["methods"]):
                m = m_st["methods"][mid]
                ver = m.get("latest") or {}
                L.append(f"### `{mid}` {m.get('title','')}（v{ver.get('version',1)}, {m.get('origin')}）")
                for p in (ver.get("params") or []):
                    L.append(f"- {p['name']}：{p['value']}  〔来源：`{p['src']}`〕")
                for stp in (ver.get("steps") or []):
                    L.append(f"  1. {stp}")
                L.append("")
        else:
            L += ["- （方法台账为空：请先用 `method_record` 或 `kb_ask` 从原文核参数，严禁凭常识写参数。）", ""]
        L += ["## 三、Results 实测定量汇总（写结果只能用下表数字）", ""]
        if agg:
            L += ["| 对象 | 指标 | 均值 ± SD | 单位 | n | 溯源 |", "|---|---|---|---|---|---|"]
            for r in agg:
                v_s = f"{r['mean']:g}" + (f" ± {r['sd']:g}" if r["sd"] is not None else "")
                L.append(f"| {r['code']} | {r['metric']} | {v_s} | {r['unit'] or '—'} | {r['n']} | LAB {r['seqs']} |")
        else:
            L += ["- **目前定量测量为 0 条** —— 结果段不得写出任何具体效应值或显著性统计结论！"]
        L.append("")
        if pat_alerts:
            L += ["## 四、⚠️ 投稿前专利新颖性红线提醒", ""]
            for a in pat_alerts:
                L.append(f"- [{a['severity']}] {a['message']}")
            L.append("")
        prompt = (
            f"请基于课题「{t_meta['title']}（{s}）」的实测数据包撰写论文相关章节"
            "（先调用 topic_ecosystem(action='handoff', target='manuscript', write_to_workspace=True) "
            "将实验数据包与 lab.csv 写入当前工作区再按规范写作）：\n"
            f"- 研究问题：{t_meta['question'] or s}\n"
            "- 严格约束：所有方法参数必须逐字取自 METHODS.jsonl 最新版与文献页码，所有数字必须可由 lab.csv 复算；"
            "定量为 0 的指标或缺实验供数的章节（starved）只能显式标注待补，绝不允许补充未测数值。"
        )
        out_name = "论文实测数据包.md"
        target_preset = "paper-writing"

    elif tgt == "group_meeting":
        title = f"{t_meta['title']} · 组会汇报与预演数据包"
        pp = _L.project_progress(s, root=root)
        L += [f"# {title}", "", f"- 课题：`{s}` ｜ 总体实验进度：{pp['overall_progress_pct']}% ｜ "
              f"方案严谨度：{pa.get('score') if pa.get('score') is not None else '—'}/100",
              f"- 组会就绪度：{eco['readiness']['group_meeting']['score']}/100", ""]
        L += ["## 一、本周实验推进与随访排期", ""]
        for ex in pp.get("experiments") or []:
            L.append(
                f"- `{ex['id']}` **{ex.get('title','')}**｜状态 `{ex.get('status')}` ({ex.get('progress',0)}%)"
                f"｜对照 `{ex.get('controls') or '未标'}`｜n `{ex.get('n') or '未标'}`｜跟进 `{ex.get('follow_up_at') or ex.get('due') or '—'}`"
            )
        if not pp.get("experiments"):
            L.append("- （尚无实验计划步骤记录）")
        L.append("")
        L += ["## 二、核心实测数据与缺失提醒", ""]
        if agg:
            for r in agg:
                v_s = f"{r['mean']:g}" + (f" ± {r['sd']:g}" if r["sd"] is not None else "")
                L.append(f"- {r['code']} · {r['metric']} = **{v_s}** {r['unit']} (n={r['n']}, `LAB {r['seqs']}`)")
        else:
            L.append(f"- ⚠️ 目前 0 条定量测量（仅 {len(lab_st.get('observes') or [])} 条定性观察），上台前先补关键对照测量。")
        L.append("")
        if blockers or (pa.get("issues")):
            L += ["## 三、当前主要卡点与严谨性隐患（台下导师最可能问住的点）", ""]
            for b in blockers[:5]:
                L.append(f"- 卡点 `{b['id']}`：{b['what']}")
            for iss in (pa.get("issues") or [])[:5]:
                L.append(f"- 设计 [{iss['severity']}]：{iss['what']}（建议：{iss['fix']}）")
            L.append("")
        if advisor_slug:
            adv_ctx = _A.context_text(advisor_slug, goal="明天组会汇报预演", root=root, include_other_redlines=True)
            if adv_ctx:
                L += ["## 四、按当前导师模型预判追问焦点", "", adv_ctx[:1000], ""]
        prompt = (
            f"明天组会要汇报课题「{t_meta['title']}（{s}）」，请先调用 topic_ecosystem(action='handoff', "
            "target='group_meeting', write_to_workspace=True) 获取最新数据表与卡点：\n"
            "请调用 compose_deck 基于工作区《组会汇报数据包.md》和 lab.csv 生成组会汇报 PPT，"
            "并在每页讲稿备注中附带按导师追问焦点预判会被问住的问题、台账证据与应答要点。"
        )
        out_name = "组会汇报数据包.md"
        target_preset = "deck"

    else:  # diagram
        title = f"{t_meta['title']} · 机制与技术路线图要素"
        L += [f"# {title}", "", f"- 研究问题：{t_meta['question'] or '—'}"]
        if ol.get("thesis"):
            L.append(f"- 核心论点：{ol['thesis']}")
        L += ["", "## 实验处理路径与关键步骤", ""]
        for ex in sorted((lab_st.get("experiments") or {}).values(), key=lambda x: str(x.get("id") or "")):
            L.append(
                f"- [{ex['id']}] {ex.get('title','')}（对照：{ex.get('controls') or '—'}；"
                f"方法：{ex.get('method_id') or '—'}；指标：{'、'.join(ex.get('metrics') or []) or '—'}）"
            )
        if m_st.get("methods"):
            L += ["", "## 关键方法参数节点", ""]
            for mid in sorted(m_st["methods"]):
                m = m_st["methods"][mid]
                ver = m.get("latest") or {}
                stp_s = " -> ".join((ver.get("steps") or [])[:4]) or "—"
                L.append(f"- `{mid}` {m.get('title','')}: {stp_s}")
        prompt = (
            f"请根据课题「{t_meta['title']}（{s}）」的实验设计与方法链路（先调用 "
            "topic_ecosystem(action='handoff', target='diagram', write_to_workspace=True) 读取要素表），"
            "使用 diagram_svg 生成一张结构清晰的技术路线 / 机制流程图：区分实验组、对照组与关键方法步骤，并在末端标出定量读出指标。"
        )
        out_name = "机制图要素包.md"
        target_preset = "figure"

    md_text = "\n".join(L) + "\n"
    written: list[str] = []
    verified = True
    if write_dir is not None:
        wd = Path(write_dir)
        wd.mkdir(parents=True, exist_ok=True)
        p_md = wd / out_name
        p_md.write_text(md_text, encoding="utf-8", newline="\n")
        ok_md = p_md.read_text(encoding="utf-8", errors="replace") == md_text
        written.append(out_name)
        verified = verified and ok_md
        if csv_txt.strip() and tgt in ("manuscript", "group_meeting"):
            p_csv = wd / "lab.csv"
            p_csv.write_text(csv_txt, encoding="utf-8", newline="\n")
            ok_csv = p_csv.read_text(encoding="utf-8", errors="replace") == csv_txt
            written.append("lab.csv")
            verified = verified and ok_csv

    return {
        "ok": True,
        "verified": verified,
        "slug": s,
        "target": tgt,
        "title": title,
        "md": md_text,
        "csv_text": csv_txt,
        "n_measures": len(lab_st.get("measures") or []),
        "n_methods": len(m_st.get("methods") or {}),
        "patent_alerts": pat_alerts,
        "readiness": eco["readiness"],
        "prompt": prompt,
        "preset": target_preset,
        "file_name": out_name,
        "files_written": written,
    }


def apply_mentor_findings(slug: str, findings=None, *, review_text: str = "",
                          root=None, create_blockers: bool = True,
                          create_todos: bool = True) -> dict:
    """将导师评审/预演结论幂等转入课题卡点（BLOCKERS.jsonl）与实验整改待办（LAB.jsonl）。"""
    s = str(slug or "").strip()
    if not s or _T.read_topic(s, root=root) is None:
        raise ValueError(f"课题不存在：{s!r}")

    parsed_rows: list[dict] = []
    if isinstance(findings, list) and findings:
        for it in findings:
            if isinstance(it, dict):
                parsed_rows.append(dict(it))
    elif review_text and str(review_text).strip():
        from . import mentor_review as _MR
        _, fs = _MR.parse_findings(review_text)
        for f in fs:
            tag = str(getattr(f, "question", "") or getattr(f, "severity", "") or "P1").strip()
            sev = str(getattr(f, "severity", "") or tag or "P1").strip()
            parsed_rows.append({
                "tag": tag, "severity": sev,
                "lens": str(getattr(f, "lens", "") or ""),
                "title": str(getattr(f, "issue", "") or ""),
                "location": str(getattr(f, "location", "") or ""),
                "evidence": str(getattr(f, "evidence", "") or ""),
                "fix": str(getattr(f, "recommended_fix", "") or ""),
            })

    if not parsed_rows:
        raise ValueError("没有可落地的导师诊断条目（请提供 findings 数组或含 [P0]/[Q1] 的评审文本）")

    existing_blockers = {_norm_txt(b.get("what", "")) for b in _T.open_blockers(s, root=root)}
    lab_st = _L.state(s, root=root)
    existing_todo_ids = set((lab_st.get("todos") or {}).keys())
    existing_todo_whats = {_norm_txt(t.get("what", "")) for t in (lab_st.get("todos") or {}).values()}

    blockers_added: list[dict] = []
    todos_added: list[dict] = []
    skipped: list[str] = []
    all_verified = True

    for it in parsed_rows[:20]:
        tag = str(it.get("tag") or it.get("question") or it.get("severity") or "P1").strip()
        sev = str(it.get("severity") or tag).upper()
        title = str(it.get("title") or it.get("issue") or "").strip()
        loc = str(it.get("location") or "").strip()
        ev = str(it.get("evidence") or "").strip()
        fix = str(it.get("fix") or it.get("recommended_fix") or it.get("how") or "").strip()
        lens = str(it.get("lens") or "").strip()
        if not title and not ev and not fix:
            continue

        b_what = f"[{tag}] {title or ev[:80]}"
        if create_blockers and (sev.startswith(("P0", "P1", "Q")) or tag.startswith("Q")):
            if _norm_txt(b_what) in existing_blockers:
                skipped.append(f"blocker:{b_what[:40]}")
            else:
                tried_list = [x for x in (ev[:180], f"镜头：{lens}" if lens else "") if x]
                bres = _T.add_blocker(s, b_what, tried=tried_list, where=loc[:120], root=root)
                all_verified = all_verified and bool(bres.get("verified"))
                existing_blockers.add(_norm_txt(b_what))
                blockers_added.append({"id": bres.get("id"), "what": b_what, "where": loc})

        if create_todos and (fix or title):
            t_what = f"[{tag}] 整改：{title or ''}" + (f" → {fix}" if fix else "")
            t_what = t_what.strip()[:260]
            sig = hashlib.sha1(f"{tag}|{title}|{loc}".encode("utf-8")).hexdigest()[:6].upper()
            tid = f"MT-{sig}"
            if tid in existing_todo_ids or _norm_txt(t_what) in existing_todo_whats:
                skipped.append(f"todo:{tid}")
            else:
                lres = _L.record(
                    s, "todo", root=root,
                    id=tid, what=t_what,
                    how=f"源自导师诊断（{lens or 'mentor'} · {loc or '正文'}）",
                    priority="high" if sev.startswith(("P0", "Q")) else "normal",
                )
                all_verified = all_verified and bool(lres.get("verified"))
                existing_todo_ids.add(tid)
                existing_todo_whats.add(_norm_txt(t_what))
                todos_added.append({"id": tid, "what": t_what})

    return {
        "ok": True,
        "verified": all_verified,
        "slug": s,
        "blockers_added": blockers_added,
        "todos_added": todos_added,
        "skipped": skipped,
    }

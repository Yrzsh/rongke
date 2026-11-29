# -*- coding: utf-8 -*-
"""常驻插件：中文期刊综述稿件体例 + 稿件台可视化（2026-11-09）。

## 为什么是「常驻」而不是预设

稿件台本来就是前端，格式体例是每场写稿都该在场的基础约束 —— 不该让人
先点一个胶囊才生效。本文件声明 `ALWAYS_ON = True`，由 `caps.mount_preset()`
无条件装载；**任何预设 JSON 都不点名它**，前端也没有对应胶囊。删掉这个
`.py`，整条能力自动退回原样（注册表里没有 ⇒ 不挂载、不报错）。

纯计算与视图渲染逻辑已下沉至 `rongke/manuscript.py`，本文件只保留常驻能力
装配与三个 AI 工具薄封装，并按原名再导出全部领域函数以保持兼容。
"""
from __future__ import annotations

import json
from pathlib import Path

from rongke.caps import register
from rongke.manuscript import (
    VOICE,
    _CSS,
    _RE_BRACKET_HEAD,
    _RE_CHAPTER,
    _RE_CITE,
    _RE_CN_CHAPTER,
    _RE_CN_NUM,
    _RE_INTERNAL_DOCID,
    _RE_MD_HEAD,
    _RE_MULTI_NUM,
    _RE_PLAIN_NUM,
    _RE_PROCESS_NOTE,
    _RE_REF_ENTRY,
    _RE_ZERO_HEAD,
    _lint_metrics,
    _write_back,
    check,
    desk_data,
    normalize,
    render_html,
    toc_of,
)
from rongke.tool_sdk import DeskCapability, register_tool_specs, safe_workspace_path

#: 常驻标记：`caps.always_on_capabilities()` 只认这个。
ALWAYS_ON = True

_SECTION = "external-manuscript-desk"


def _sync_aiwriter_to_litpool(aw_state: dict, root: Path) -> None:
    """将 写作台.json 中的检索、准则、筛选、多模态卡片与冻结大纲回写到 文献池.json（保持双源同源）。"""
    from rongke import litpool as _LP

    pool_file = root / _LP.STATE_NAME
    aw_pool = aw_state.get("pool") or []
    aw_crit = aw_state.get("criteria") or []
    aw_queries = aw_state.get("queries") or []
    if not pool_file.is_file() and not (aw_pool or aw_crit or aw_queries):
        return

    # 兼容外部/单测手工构造的 dict-entries 格式（不强行改写其结构）
    if pool_file.is_file():
        try:
            raw_obj = json.loads(pool_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw_obj = None
        if isinstance(raw_obj, dict) and isinstance(raw_obj.get("entries"), dict) and raw_obj.get("schema") != _LP.SCHEMA_VERSION:
            if aw_crit:
                raw_obj["criteria"] = [
                    {"id": str(c.get("id") or f"c{i}"), "text": str(c.get("text") or "").strip()}
                    for i, c in enumerate(aw_crit, 1) if str(c.get("text") or "").strip()
                ]
            entries_dict = raw_obj["entries"]
            for ae in aw_pool:
                if not isinstance(ae, dict):
                    continue
                did = str(ae.get("doc_id") or "").strip()
                if not did:
                    continue
                target_k = next((k for k, v in entries_dict.items()
                                 if str((v or {}).get("doc_id") or k).strip().lower() == did.lower()), did)
                cur = entries_dict.setdefault(target_k, {"doc_id": did})
                ascr = ae.get("screening")
                if isinstance(ascr, dict) and ascr.get("verdict") in ("include", "exclude"):
                    cur["screening"] = dict(ascr)
                if ae.get("cards") and not cur.get("cards"):
                    cur["cards"] = list(ae["cards"])
            _write_back(pool_file, json.dumps(raw_obj, ensure_ascii=False, indent=1))
            return

    lp = _LP.load(pool_file)
    queries = lp.setdefault("queries", [])
    q_set = {str(q.get("q") or "").strip() for q in queries if isinstance(q, dict) and str(q.get("q") or "").strip()}
    for q in aw_queries:
        if isinstance(q, dict):
            qs = str(q.get("query") or q.get("q") or "").strip()
            qsrc = str(q.get("source") or "paper_studio").strip()
            qn = int(q.get("n_hits") or 0)
        else:
            qs = str(q or "").strip()
            qsrc = "paper_studio"
            qn = 0
        if qs and qs not in q_set:
            queries.append({"q": qs, "source": qsrc, "n_returned": qn, "n_dup": 0, "n_new": 0})
            q_set.add(qs)

    def _ensure_fallback_query() -> str:
        if "paper_studio" not in q_set:
            queries.append({"q": "paper_studio", "source": "paper_studio",
                            "n_returned": len(aw_pool), "n_dup": 0, "n_new": len(aw_pool)})
            q_set.add("paper_studio")
        return "paper_studio"

    if aw_crit:
        lp["criteria"] = [
            {"id": str(c.get("id") or f"c{i}"),
             "text": str(c.get("text") or "").strip(),
             "rule": str(c.get("text") or "").strip()}
            for i, c in enumerate(aw_crit, 1) if str(c.get("text") or "").strip()
        ]
    declared_ids = [str(c.get("id") or "") for c in (lp.get("criteria") or []) if isinstance(c, dict) and c.get("id")]

    idx = _LP._lookup_index(lp)
    for ae in aw_pool:
        if not isinstance(ae, dict):
            continue
        did = _LP._norm_id(ae.get("doc_id"))
        if not did:
            continue
        doi_norm = _LP._norm_doi(ae.get("doi"))
        cur = idx.get(did) or (idx.get(doi_norm) if doi_norm else None)
        if cur is None:
            fb = str(ae.get("found_by") or "").strip()
            if not fb or fb not in q_set:
                fb = _ensure_fallback_query()
            cur = {
                "doc_id": did,
                "doi": str(ae.get("doi") or "").strip(),
                "title": str(ae.get("title") or "").strip(),
                "year": ae.get("year") or "",
                "found_by": fb,
                "fulltext": {"ok": False, "chars": 0, "text": ""},
                "screening": {"verdict": "unscreened", "criteria": {}, "reason": "", "by": ""},
                "cards": [],
                "chapter": "",
            }
            for fk in ("authors", "journal", "volume", "issue", "pages", "doc_type"):
                if ae.get(fk):
                    cur[fk] = ae[fk]
            lp.setdefault("entries", []).append(cur)
            idx[did] = cur
            if doi_norm:
                idx[doi_norm] = cur
        else:
            if str(cur.get("found_by") or "").strip() not in q_set:
                cur["found_by"] = _ensure_fallback_query()
            for fk in ("title", "doi", "year", "authors", "journal", "volume", "issue", "pages", "doc_type"):
                if not cur.get(fk) and ae.get(fk):
                    cur[fk] = ae[fk]

        aft = ae.get("fulltext") if isinstance(ae.get("fulltext"), dict) else {}
        cft = cur.setdefault("fulltext", {"ok": False, "chars": 0, "text": ""})
        a_txt = str(aft.get("text") or "")
        if a_txt.strip() and not str(cft.get("text") or "").strip():
            cft["text"] = a_txt
            cft["chars"] = max(int(cft.get("chars") or 0), len(a_txt))
            cft["ok"] = True
        elif aft.get("ok") or aft.get("file"):
            cft["ok"] = bool(cft.get("ok") or aft.get("ok"))
            cft["chars"] = max(int(cft.get("chars") or 0), int(aft.get("chars") or 0))
            if aft.get("file") and not cft.get("file"):
                cft["file"] = str(aft["file"])
            if aft.get("download_status") and not cft.get("download_status"):
                cft["download_status"] = str(aft["download_status"])

        ascr = ae.get("screening") if isinstance(ae.get("screening"), dict) else {}
        av = str(ascr.get("verdict") or "")
        if av in ("include", "exclude"):
            old_scr = cur.get("screening") if isinstance(cur.get("screening"), dict) else {}
            crit_map = dict(old_scr.get("criteria") or {})
            met = {str(x) for x in (ascr.get("criteria_met") or [])}
            for cid_k in declared_ids:
                crit_map[cid_k] = (av == "include") if (not met or cid_k in met) else False
            cur["screening"] = {
                "verdict": av,
                "reason": str(ascr.get("reason") or old_scr.get("reason") or "paper_studio"),
                "by": str(old_scr.get("by") or "paper_studio"),
                "criteria": crit_map,
            }

        acards = ae.get("cards") or []
        if acards:
            cur_cards = cur.setdefault("cards", [])
            have_cq = {(str(c.get("claim") or ""), str(c.get("quote") or "")) for c in cur_cards if isinstance(c, dict)}
            for c in acards:
                if not isinstance(c, dict):
                    continue
                clm = str(c.get("claim") or "").strip()
                qt = str(c.get("quote") or clm).strip()
                try:
                    pg = max(1, int(c.get("page") or 1))
                except (TypeError, ValueError):
                    pg = 1
                if clm and (clm, qt) not in have_cq:
                    cur_cards.append({
                        "doc_id": cur["doc_id"],
                        "claim": clm,
                        "page": pg,
                        "quote": qt,
                        "quote_in_fulltext": bool(c.get("quote_in_fulltext")),
                        "modality": str(c.get("modality") or "text"),
                        "info_tag": str(c.get("info_tag") or ""),
                    })
                    have_cq.add((clm, qt))

    for ch in (aw_state.get("outline") or []):
        cid = str(ch.get("cid") or "")
        for raw_d in (ch.get("doc_ids") or []):
            ent = idx.get(_LP._norm_id(raw_d)) or idx.get(_LP._norm_doi(raw_d))
            if ent is not None and not ent.get("chapter"):
                ent["chapter"] = cid

    lp["outline_frozen"] = bool(aw_state.get("outline_frozen"))
    if aw_state.get("outline"):
        lp["frozen_outline"] = {
            "frozen": bool(aw_state.get("outline_frozen")),
            "chapters": [
                {
                    "cid": ch.get("cid"),
                    "title": ch.get("title"),
                    "required_info": ch.get("required_info") or [],
                    "doc_ids": ch.get("doc_ids") or [],
                }
                for ch in (aw_state.get("outline") or [])
            ],
        }
    _LP.save(lp, pool_file)


def _load_aiwriter():
    """按 `__file__` 反查项目根并按需导入独立包 aiwriter（不在 mount 期导入）。"""
    import sys
    root = Path(__file__).resolve().parents[2]
    s = str(root)
    if s not in sys.path:
        sys.path.insert(0, s)
    try:
        import aiwriter
    except Exception:                                        # noqa: BLE001
        return None
    if not all(hasattr(aiwriter, n) for n in ("Writer", "apply")):
        return None
    return aiwriter

__all__ = [
    "ALWAYS_ON", "VOICE", "ManuscriptDesk",
    "toc_of", "_lint_metrics", "check", "normalize",
    "desk_data", "render_html", "_write_back",
    "_RE_MD_HEAD", "_RE_BRACKET_HEAD", "_RE_CN_CHAPTER", "_RE_CN_NUM",
    "_RE_MULTI_NUM", "_RE_PLAIN_NUM", "_RE_CHAPTER", "_RE_CITE",
    "_RE_REF_ENTRY", "_RE_INTERNAL_DOCID", "_RE_PROCESS_NOTE", "_RE_ZERO_HEAD",
    "_CSS",
]


def _register_tools(ctx: dict, cfg: dict) -> list[str]:
    registry = ctx.get("registry")
    if registry is None:
        return []
    keep_backup = bool(cfg.get("keep_backup", True))
    page = str(cfg.get("page") or "稿件台.html")
    data_name = str(cfg.get("data") or "稿件台.json")

    def _read(text: str, path: str) -> tuple[str, str]:
        if str(text or "").strip():
            return str(text), "(传入全文)"
        raw = str(path or "").strip() or "综述.md"
        try:
            p = safe_workspace_path(raw)
            return p.read_text(encoding="utf-8", errors="replace"), str(raw)
        except (ValueError, OSError) as ex:
            return "", f"读不到 {raw}：{type(ex).__name__}"

    def _fn_check(text: str = "", path: str = "") -> str:
        body, src = _read(text, path)
        if not body:
            return json.dumps({"ok": False, "error": src}, ensure_ascii=False)
        r = check(body)
        # 体例要求走工具回包（过程反馈），不塞进 SYSTEM：常驻插件在场 ≠
        # 每场都改系统提示。模型调一次检查就拿到同一份单源正文。
        return json.dumps({"ok": True, "source": src, "hard": r["hard"],
                           "soft": r["soft"], "issues": r["issues"],
                           "metrics": r["metrics"], "rules": VOICE},
                          ensure_ascii=False)

    def _fn_fix(text: str = "", path: str = "", out: str = "") -> str:
        body, src = _read(text, path)
        if not body:
            return json.dumps({"ok": False, "error": src}, ensure_ascii=False)
        new, changes = normalize(body)
        raw_out = str(out or "").strip() or (str(path or "").strip() if path else "综述_规范.md")
        try:
            target = safe_workspace_path(raw_out)
        except ValueError as ex:
            return json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False)
        if str(path or "").strip() and not str(out or "").strip() and keep_backup:
            try:
                srcp = safe_workspace_path(str(path))
                srcp.with_suffix(srcp.suffix + ".bak").write_text(
                    srcp.read_text(encoding="utf-8"), encoding="utf-8")
            except (ValueError, OSError):
                pass
        ok = _write_back(target, new)
        after = check(new)
        return json.dumps({"ok": ok, "output": str(raw_out), "changes": changes,
                           "before": check(body)["hard"], "after": after["hard"],
                           "issues_after": after["issues"]}, ensure_ascii=False)

    def _fn_desk(text: str = "", path: str = "") -> str:
        body, src = _read(text, path)
        if not body:
            return json.dumps({"ok": False, "error": src}, ensure_ascii=False)
        d = desk_data(body)
        try:
            data_dest = safe_workspace_path(data_name)
            page_dest = safe_workspace_path(page)
        except ValueError as ex:
            return json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False)
        ok_json = _write_back(data_dest,
                              json.dumps(d, ensure_ascii=False, indent=1))
        ok_html = _write_back(page_dest, render_html(d))
        return json.dumps({
            "ok": ok_json and ok_html, "page": page, "data": data_name,
            "source": src, "chapters": len(d["blocks"]),
            "hard": d["report"]["hard"], "soft": d["report"]["soft"],
            "hint": f"前端产物列表里点开 {page} 即可查看（/api/artifact 不带 dl 时按 text/html 内联）",
        }, ensure_ascii=False)

    def _fn_paper_studio(action=None, path: str = "", text: str = "", out: str = "") -> str:
        """AI 全流程增量写作工坊统一写改入口（写作台状态机 + 散装文稿体例清洗 fix_md + 稿件台视图 desk）。"""
        aw = _load_aiwriter()
        if action is None:
            if str(path or "").strip() or str(text or "").strip():
                d_res = json.loads(_fn_desk(text=text, path=path))
                d_res["op"] = "desk"
                d_res["receipt"] = {
                    "op": "desk",
                    "ok": bool(d_res.get("ok")),
                    "page": d_res.get("page"),
                    "chapters": d_res.get("chapters"),
                    "hard": d_res.get("hard"),
                }
                return json.dumps(d_res, ensure_ascii=False)
            return json.dumps({
                "ok": True,
                "advisory": True,
                "op": "guide",
                "guide": (aw.GUIDE + "\n额外支持散文稿直接清洗/生成视图：op='fix_md'（同原 manuscript_fix）与 op='desk'（同原 manuscript_desk）。") if aw else "",
                "ops": (list(aw.OPS) if aw else []) + ["fix_md", "desk"],
            }, ensure_ascii=False)
        if aw is None:
            return json.dumps({"ok": False, "error": "aiwriter 模块不可用"}, ensure_ascii=False)
        root = Path.cwd()
        act = action
        if isinstance(act, str):
            try:
                act = json.loads(act)
            except ValueError as ex:
                return json.dumps({"ok": False, "error": f"action 不是合法 JSON：{ex}"}, ensure_ascii=False)
        if not isinstance(act, dict):
            return json.dumps({"ok": False, "error": "action 必须是对象"}, ensure_ascii=False)
        act = dict(act)
        op = str(act.get("op") or "").strip()
        if op == "fix_md":
            f_res = json.loads(_fn_fix(
                text=str(act.get("text") if "text" in act else text or ""),
                path=str(act.get("path") if "path" in act else path or ""),
                out=str(act.get("out") or out or ""),
            ))
            f_res["op"] = "fix_md"
            f_res["receipt"] = {
                "op": "fix_md",
                "ok": bool(f_res.get("ok")),
                "output": f_res.get("output"),
                "before": f_res.get("before"),
                "after": f_res.get("after"),
            }
            return json.dumps(f_res, ensure_ascii=False)
        if op == "desk":
            d_res = json.loads(_fn_desk(
                text=str(act.get("text") if "text" in act else text or ""),
                path=str(act.get("path") if "path" in act else path or ""),
            ))
            d_res["op"] = "desk"
            d_res["receipt"] = {
                "op": "desk",
                "ok": bool(d_res.get("ok")),
                "page": d_res.get("page"),
                "chapters": d_res.get("chapters"),
                "hard": d_res.get("hard"),
            }
            return json.dumps(d_res, ensure_ascii=False)
        try:
            for pk in ("state_path", "path"):
                if act.get(pk):
                    act[pk] = str(safe_workspace_path(act[pk], root, allow_abs=False))
            out_raw = str(out or act.get("out") or "").strip()
            if out_raw:
                out_safe = safe_workspace_path(out_raw, root, allow_abs=False)
                act["out"] = str(out_safe)
            else:
                out_safe = None
        except ValueError as ex:
            return json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False)

        # 轻量增量桥接：若工作区 文献池.json 有尚未进入 写作台.json 的新条目，执行前自动吸收
        state_file = Path(act["state_path"]) if act.get("state_path") else (root / aw.STATE_NAME)
        _SYNC_BEFORE_OPS = (
            "status", "batch_screen", "add_cards", "analyze_multimodal", "mark_download",
            "set_outline", "bind_chapter", "freeze_outline",
            "register_figure", "register_table",
            "evidence_pack", "write_section", "patch_section",
            "diagnose", "compile", "assemble", "verify",
        )
        if op in _SYNC_BEFORE_OPS:
            pool_file = root / "文献池.json"
            if pool_file.is_file():
                try:
                    from rongke import litpool as _LP
                    pdata = json.loads(pool_file.read_text(encoding="utf-8"))
                    p_entries = pdata.get("entries") if isinstance(pdata, dict) else pdata
                    if not state_file.is_file():
                        has_new = bool(p_entries)
                    else:
                        cur_st = aw.load(state_file)
                        have_ids = set()
                        for e in (cur_st.get("pool") or []):
                            if not isinstance(e, dict):
                                continue
                            if e.get("doc_id"):
                                have_ids.add(_LP._norm_id(e["doc_id"]))
                            nd = _LP._norm_doi(e.get("doi"))
                            if nd:
                                have_ids.add(nd)
                        has_new = False
                        if isinstance(p_entries, dict):
                            for k, v in p_entries.items():
                                kd = _LP._norm_id((v or {}).get("doc_id") if isinstance(v, dict) else k) or _LP._norm_id(k)
                                vd = _LP._norm_doi((v or {}).get("doi") if isinstance(v, dict) else "")
                                if (kd and kd not in have_ids) and (not vd or vd not in have_ids):
                                    has_new = True
                                    break
                        elif isinstance(p_entries, list):
                            for x in p_entries:
                                if not isinstance(x, dict):
                                    continue
                                xd = _LP._norm_id(x.get("doc_id"))
                                vd = _LP._norm_doi(x.get("doi"))
                                if (xd and xd not in have_ids) and (not vd or vd not in have_ids):
                                    has_new = True
                                    break
                    if has_new:
                        aw.Writer(root, state_name=state_file.name).apply({"op": "sync_workspace"})
                except (OSError, ValueError):
                    pass

        # PDF / 磁盘全文直连 analyze_multimodal 桥接：若只有 fulltext.file（如刚下完的 PDF）而缺 text，自动提取后喂入
        if op == "analyze_multimodal":
            try:
                from rongke.kb_convert import PdfConverter, extract_multimodal_kb
                cur_st_mm = aw.load(state_file) if state_file.is_file() else {}
                mm_pool = {
                    str(e.get("doc_id") or "").strip().lower(): e
                    for e in (cur_st_mm.get("pool") or []) if isinstance(e, dict)
                }
                mm_items = act.get("docs") if isinstance(act.get("docs"), list) else ([act] if act.get("doc_id") else [])
                for it in mm_items:
                    if not isinstance(it, dict) or str(it.get("text") or "").strip():
                        continue
                    did_k = str(it.get("doc_id") or "").strip().lower()
                    ent_mm = mm_pool.get(did_k) or {}
                    ft_mm = ent_mm.get("fulltext") if isinstance(ent_mm.get("fulltext"), dict) else {}
                    if str(ft_mm.get("text") or "").strip():
                        continue
                    cands = []
                    raw_f = str(it.get("file") or ft_mm.get("file") or "").strip()
                    if raw_f:
                        cands.append(raw_f)
                    if did_k:
                        for sub_dir in ("fulltext", "pdfs", "."):
                            for ext in (".md", ".xml", ".txt", ".pdf"):
                                cands.append(f"{sub_dir}/{did_k}{ext}" if sub_dir != "." else f"{did_k}{ext}")
                    src_p: Path | None = None
                    for c_raw in cands:
                        try:
                            cp = safe_workspace_path(c_raw, root, allow_abs=True)
                            if cp.is_file() and (cp == root or root in cp.parents):
                                src_p = cp
                                break
                        except ValueError:
                            continue
                    if src_p is not None:
                        suf = src_p.suffix.lower()
                        raw_body = ""
                        if suf == ".pdf":
                            md_peer = src_p.with_suffix(".md")
                            if md_peer.is_file():
                                raw_body = md_peer.read_text(encoding="utf-8", errors="replace")
                            else:
                                conv = PdfConverter().convert(src_p, need_text=True)
                                if conv.ok and conv.text.strip():
                                    raw_body = conv.text
                        elif suf in (".md", ".markdown", ".xml", ".txt"):
                            raw_body = src_p.read_text(encoding="utf-8", errors="replace")
                        if raw_body.strip():
                            it["text"] = raw_body
                            mm_res = extract_multimodal_kb(
                                raw_body, doc_id=str(it.get("doc_id") or did_k),
                                title=str(ent_mm.get("title") or ""), source_file=str(src_p),
                            )
                            if mm_res.get("ok"):
                                mods = mm_res.get("modalities") or {}
                                if mods.get("tables") and not it.get("tables"):
                                    it["tables"] = [
                                        {"caption": t.get("caption", ""), "headers": t.get("columns", []), "rows": t.get("rows", [])}
                                        for t in mods["tables"]
                                    ]
                                if mods.get("figures") and not it.get("figures"):
                                    it["figures"] = [
                                        {"caption": f.get("caption", ""), "source": f.get("image_path", "")}
                                        for f in mods["figures"]
                                    ]
                                if mods.get("metrics") and not it.get("metrics"):
                                    it["metrics"] = [f"{m.get('value', '')}：{m.get('context', '')}".strip("：") for m in mods["metrics"]]
            except Exception:                                # noqa: BLE001
                pass

        dest_md: Path | None = None
        if op in ("compile", "assemble"):
            try:
                if out_safe is not None:
                    dest_md = out_safe
                else:
                    default_name = "综述.md"
                    if state_file.is_file() and not (root / "综述.md").is_file():
                        st_mode = aw.load(state_file).get("mode")
                        if st_mode == "empirical":
                            default_name = "论文.md"
                    dest_md = safe_workspace_path(default_name, root, allow_abs=False)
            except ValueError as ex:
                return json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False)
            if keep_backup and dest_md.is_file():
                try:
                    bak = dest_md.with_suffix(dest_md.suffix + ".bak")
                    bak.write_text(dest_md.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
                except OSError:
                    pass

        res = aw.Writer(root).apply(act, out_md=dest_md)
        if not isinstance(res, dict):
            return json.dumps({"ok": False, "error": "aiwriter 返回异常"}, ensure_ascii=False)

        # 反向回写 写作台.json -> 文献池.json（使 litpool_guard 与 readiness 五连读回同源一致）
        _SYNC_BACK_OPS = frozenset({
            "new", "record_search", "ingest_docs", "mark_download",
            "analyze_multimodal", "declare_criteria", "batch_screen", "add_cards",
            "set_outline", "bind_chapter", "freeze_outline", "unfreeze_outline",
            "tune", "assemble", "compile",
        })
        if res.get("ok") and op in _SYNC_BACK_OPS:
            try:
                _sync_aiwriter_to_litpool(aw.load(res.get("state_path") or state_file), root)
            except Exception:                                # noqa: BLE001
                pass

        # 大纲投影：set_outline / bind_chapter / freeze_outline 自动同步导出标准 outline.md，打通大纲硬门
        if res.get("ok") and op in ("set_outline", "bind_chapter", "freeze_outline") and hasattr(aw, "export_outline_markdown"):
            try:
                st_ol = aw.load(res.get("state_path") or state_file)
                ol_md = aw.export_outline_markdown(st_ol)
                if ol_md.strip():
                    ol_dest = safe_workspace_path("outline.md", root, allow_abs=False)
                    if keep_backup and ol_dest.is_file() and not ol_dest.with_suffix(".md.bak").exists():
                        try:
                            ol_dest.with_suffix(".md.bak").write_text(
                                ol_dest.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
                        except OSError:
                            pass
                    if _write_back(ol_dest, ol_md):
                        res["outline_md"] = "outline.md"
            except Exception:                                # noqa: BLE001
                pass

        # 组装后联动 Rongke 体例检查 / 写作指标 / 稿件台视图 / 图表登记同步（只给审计反馈，不加门）
        compiled_text = str(res.pop("markdown", "") or "")
        if res.get("ok") and op in ("compile", "assemble") and compiled_text:
            chk = check(compiled_text)
            res["manuscript_check"] = {"hard": chk["hard"], "soft": chk["soft"], "issues": chk["issues"][:12]}
            try:
                from rongke.writing import lint as _wlint
                wl_d = _wlint(compiled_text).to_dict()
                res["writing_lint"] = {"score": wl_d.get("score"), "n_issues": len(wl_d.get("issues") or []),
                                       "issues": (wl_d.get("issues") or [])[:12]}
            except Exception:                                # noqa: BLE001
                pass
            try:
                d = desk_data(compiled_text)
                if _write_back(safe_workspace_path(data_name), json.dumps(d, ensure_ascii=False, indent=1)):
                    if _write_back(safe_workspace_path(page), render_html(d)):
                        res["desk_page"] = page
            except Exception:                                # noqa: BLE001
                pass
            # 同步已登记图表与三线表到 图表登记.json，消除 paper_studio 与 figure_guard / paper_status 双源割裂
            try:
                import re as _re
                from rongke import figure_registry as _FR
                st_cmp = aw.load(res.get("state_path") or state_file)
                ch_title_map = {str(c.get("cid") or ""): str(c.get("title") or c.get("cid") or "")
                                for c in (st_cmp.get("outline") or [])}
                def _clean_sync_cap(raw_cap: str) -> str:
                    s = str(raw_cap or "").strip().strip("*").strip()
                    s = _re.sub(r"^(?:图|表)\s*\d+\s*[　\s:：、.．|｜]+", "", s)
                    return s.strip().strip("*").strip()

                synced_v = 0
                for fid, fobj in (st_cmp.get("figures") or {}).items():
                    fkind = str(fobj.get("kind") or "figure").lower()
                    cap = _clean_sync_cap(fobj.get("caption") or "")
                    src_f = str(fobj.get("file") or "").strip() if fkind == "figure" else "(inline)"
                    if not cap or (fkind == "figure" and not src_f):
                        continue
                    slug = _re.sub(r"[^A-Za-z0-9_.:-]+", "-", str(fid)).strip("-") or "item"
                    eid = slug if slug.startswith(("fig:", "tab:")) else (("fig:" if fkind == "figure" else "tab:") + slug)
                    _FR.upsert(root, {
                        "id": eid, "kind": fkind, "caption": cap,
                        "chapter": ch_title_map.get(str(fobj.get("cid") or ""), str(fobj.get("cid") or "正文")),
                        "source": src_f, "body": str(fobj.get("markdown") or "").strip() if fkind == "table" else "",
                        "tier": "publish" if src_f.lower().endswith((".pdf", ".png", ".tif", ".tiff")) else "preview",
                        "qa": {"backend": "paper_studio", "ok": True},
                    })
                    synced_v += 1
                for tid, tobj in (st_cmp.get("tables") or {}).items():
                    cap = _clean_sync_cap(tobj.get("caption") or "")
                    hdrs = tobj.get("headers") or []
                    if not cap or not hdrs:
                        continue
                    t_lines = ["| " + " | ".join(str(h) for h in hdrs) + " |",
                               "| " + " | ".join("---" for _ in hdrs) + " |"]
                    for r in (tobj.get("rows") or []):
                        t_lines.append("| " + " | ".join(str(c) for c in r) + " |")
                    slug = _re.sub(r"[^A-Za-z0-9_.:-]+", "-", str(tid)).strip("-") or "tbl"
                    eid = slug if slug.startswith("tab:") else ("tab:" + slug)
                    _FR.upsert(root, {
                        "id": eid, "kind": "table", "caption": cap,
                        "chapter": ch_title_map.get(str(tobj.get("cid") or ""), str(tobj.get("cid") or "正文")),
                        "source": "(inline)", "body": "\n".join(t_lines),
                        "tier": "preview", "qa": {"backend": "paper_studio", "ok": True},
                    })
                    synced_v += 1
                if synced_v:
                    res["figure_registry_synced"] = synced_v
            except Exception:                                # noqa: BLE001
                pass

        if res.get("ok") and op in ("diagnose", "tune"):
            st_now = aw.load(res.get("state_path") or (root / aw.STATE_NAME))
            secs_txt = "\n\n".join(
                str((st_now.get("sections") or {}).get(ch.get("cid") or "", {}).get("content") or "")
                for ch in (st_now.get("outline") or [])
            ).strip()
            if secs_txt:
                try:
                    from rongke.writing import lint as _wlint
                    wl_d = _wlint(secs_txt).to_dict()
                    res["writing_lint"] = {"score": wl_d.get("score"), "n_issues": len(wl_d.get("issues") or []),
                                           "issues": (wl_d.get("issues") or [])[:12]}
                except Exception:                            # noqa: BLE001
                    pass

        # 紧凑回执（receipt），方便模型快速判断状态与下一步
        diag_block = res.get("diagnose") or (res if op == "diagnose" else {})
        d_counts = diag_block.get("counts") if isinstance(diag_block, dict) else None
        st_block = res.get("status") if isinstance(res.get("status"), dict) else {}
        res["receipt"] = {
            "op": op,
            "ok": bool(res.get("ok")),
            "revision": res.get("revision"),
            "total_chars": st_block.get("total_chars", res.get("total_chars", res.get("chars"))),
            "diag_counts": d_counts,
            "md": res.get("md"),
            "studio_html": res.get("studio_html"),
        }
        return json.dumps(res, ensure_ascii=False, default=str)

    specs = [
        ("manuscript_check", "只读稿件体例体检：零号章、章号连续、层级、摘要关键词、"
         "引注与文献表对应、内部标注。零副作用，不拦交付。",
         {"text": {"type": "string", "description": "稿件全文；留空则从 path 读"},
          "path": {"type": "string", "description": "工作区内稿件相对路径"}},
         [], _fn_check, False),
        ("paper_studio", "面向 AI 的统一写作与改稿工坊（状态落盘 写作台.json + 可视化 写作台.html + 稿件台.html）："
         "支持一键同步工作区（sync_workspace）、定纲冻结（set_outline/bind_chapter/freeze_outline；"
         "bind_chapter 支持 add_doc_ids/add_figure_ids 或 mode='merge' 增量追加）、"
         "先图后写（register_figure）与三线表（register_table/patch_table）、分节起草"
         "（evidence_pack/write_section/patch_section）、五维体检与安全清洗（diagnose/tune）、"
         "首现序编译落盘（compile/assemble，默认写 综述.md 并刷新稿件台），"
         "也支持直接对既有 .md 规范格式（op='fix_md'）或刷新稿件台视图（op='desk' 或仅传 path）。只给建议与审计，不设硬门。",
         {"action": {"type": "object", "description": "工坊动作 JSON，含 op：guide/status/sync_workspace/new/record_search/ingest_docs/mark_download/analyze_multimodal/declare_criteria/batch_screen/add_cards/evidence_pack/set_outline/bind_chapter/freeze_outline/unfreeze_outline/register_figure/register_table/patch_table/set_front_matter/write_section/patch_section/polish_section/polish_manuscript/diagnose/tune/assemble/verify/compile/render/snapshot/restore/fix_md/desk；留空且传 path 时刷新稿件台，全空返回指南"},
          "path": {"type": "string", "description": "可选：用于 fix_md / desk 的工作区内稿件相对路径"},
          "text": {"type": "string", "description": "可选：用于 fix_md / desk 的稿件全文（留空从 path 读）"},
          "out": {"type": "string", "description": "可选：compile/assemble/fix_md 输出路径（compile 默认 综述.md）"}},
         [], _fn_paper_studio, True),
    ]
    return register_tool_specs(registry, specs)


@register("@external/manuscript-desk")
class ManuscriptDesk(DeskCapability):
    """常驻能力：稿件体例（上游约束）+ 2 个正交工具（paper_studio 统一写改工坊 + manuscript_check 只读体检）。"""

    ALWAYS_ON = True
    id = "manuscript-desk"
    kind = "tool"
    version = "1.0.0"
    config_schema: dict[str, dict] = {}
    ALWAYS_CONFIG = {"page": "稿件台.html", "data": "稿件台.json",
                     "keep_backup": True}
    SECTION_TEXTS = {_SECTION: VOICE}
    ESSENTIAL_TOOLS = ("manuscript_check", "paper_studio")

    def mount(self, cfg, ctx):
        self.cfg = dict(cfg or {})
        self.added = _register_tools(ctx, self.cfg)
        return [f"体例段 {_SECTION}（{len(VOICE)} 字符）",
                f"注册工具 {len(self.added)} 个：{'、'.join(self.added)}",
                "格式检查只进过程反馈，不加门"]

    def provides(self) -> list[str]:
        return ["always-on:manuscript-desk", f"prompt:{_SECTION}",
                f"tools:{len(getattr(self, 'added', []))}/2",
                "desk:稿件台.json + 稿件台.html + 写作台.html"]

# -*- coding: utf-8 -*-
"""aitypeset · 增量块级排版状态面（`排版台.json`）。

给 AI 的排版操作面：
  · 稳定 `bid`（`b1`, `b2`, ...），AI 可只改某一个段落/标题/题注/文献，不用重写全文；
  · 分层读取：`describe`（章节目录与块统计）/ `inspect(ids=[...])` / `query`；
  · `diagnose` + `auto_fix`：自动检测并一键无损修复零号引言、章号断档、引注首现顺序、
    题注位置/粗体/编号及文献表内部标注；
  · 真原子事务（`.tx.json` + `os.replace`，零删除调用）+ 写后读回 + 乐观锁 + 快照回滚；
  · 多路编译：`render`（打印级 HTML + `.layout.json`）与 `export`（`md` / `tex` / `docx`）。
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from . import engine as _eng
from . import fixer as _fix
from .styles import (
    DOCX_NAME,
    HTML_NAME,
    MD_NAME,
    ROLES,
    SPEC_GUIDE,
    STATE_NAME,
    STYLES,
    TEX_NAME,
)

SCHEMA_VERSION = 2

OPS = (
    "guide", "catalog",
    "describe", "inspect", "query",
    "new", "import_markdown", "set_style", "set_meta",
    "add_block", "insert_block", "set_block", "move_block", "remove_block",
    "batch", "diagnose", "auto_fix",
    "snapshot", "restore", "render", "export",
)

GUIDE = """AI 格式排版工作台（aitypeset）：
1. 起稿：new(style=...) / import_markdown(markdown=...) / import_markdown(path=...)。
2. 增量编辑：set_style / set_meta / add_block / insert_block(after|before) /
   set_block(id, ...) / move_block(id, to_index|after|before) / remove_block(id) / batch(ops)。
3. 诊断与一键精修：diagnose 查看问题与 suggested_ops；auto_fix 自动修复零号引言、
   章号断档、引注首现序、题注归位/编号与内部标注。
4. 分层读与出图：describe / inspect(ids=[...]) / query；snapshot / restore；
   render 生成打印级 排版台.html；export(fmt="md"|"tex"|"docx") 导出交付件。"""


class StateError(ValueError):
    """动作不合法。"""


def _result(ok: bool, **kw) -> dict:
    return dict({"ok": ok, "advisory": True}, **kw)


def empty(style: str = "journal-cn") -> dict:
    st = str(style or "journal-cn")
    if st not in STYLES:
        st = "journal-cn"
    return {
        "schema": SCHEMA_VERSION,
        "style": st,
        "meta": {},
        "blocks": [],
        "revision": 0,
        "checkpoints": [],
    }


def state_path(path: str | Path = STATE_NAME) -> Path:
    p = Path(path)
    return p if p.is_absolute() else Path.cwd() / p


def save(state: dict, path: str | Path = STATE_NAME) -> dict:
    p = state_path(path)
    payload = json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
        back = p.read_text(encoding="utf-8")
    except OSError as ex:
        return _result(False, error=f"写/读回失败：{type(ex).__name__}: {ex}", path=str(p))
    return _result(back == payload, path=str(p),
                   readback_equal=(back == payload), chars=len(payload))


def load(path: str | Path = STATE_NAME) -> dict:
    p = state_path(path)
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty()
    if not isinstance(obj, dict):
        return empty()
    style = str(obj.get("style") or "journal-cn")
    if style not in STYLES:
        style = "journal-cn"
    blocks = _eng.assign_block_ids(list(obj.get("blocks") or []))
    return {
        "schema": SCHEMA_VERSION,
        "style": style,
        "meta": dict(obj.get("meta") or {}),
        "blocks": blocks,
        "revision": int(obj.get("revision") or 0),
        "checkpoints": list(obj.get("checkpoints") or []),
    }


def catalog() -> dict:
    return {
        "styles": {k: {"label": v["label"], "lang": v["lang"],
                       "columns": v["columns"], "body_pt": v["fonts"]["body"]}
                   for k, v in STYLES.items()},
        "roles": list(ROLES),
        "export_formats": ["html", "md", "tex", "docx"],
        "guide": SPEC_GUIDE,
    }


def describe_state(state: dict, *, detailed: bool = False) -> str:
    blocks = state.get("blocks") or []
    meta = state.get("meta") or {}
    title = meta.get("title") or next(
        (b.get("text") for b in blocks if b.get("role") == "title"), "未命名文稿")
    by_role: dict[str, int] = {}
    for b in blocks:
        r = str(b.get("role") or "?")
        by_role[r] = by_role.get(r, 0) + 1
    head = (f"{title} · {state.get('style', 'journal-cn')} · "
            f"rev {state.get('revision', 0)} · {len(blocks)} 块")
    if not detailed:
        return head
    lines = [head, "  构成: " + "、".join(f"{k}×{v}" for k, v in sorted(by_role.items()))]
    for b in blocks[:12]:
        lines.append(f"  {b.get('id')}[{b.get('role')}]: {str(b.get('text') or '')[:44]}")
    if len(blocks) > 12:
        lines.append(f"  …（共 {len(blocks)} 块）")
    return "\n".join(lines)


def _scene_view(state: dict) -> dict:
    blocks = state.get("blocks") or []
    return {
        "style": state.get("style", "journal-cn"),
        "revision": int(state.get("revision") or 0),
        "block_ids": [str(b.get("id")) for b in blocks],
        "headings": [{"id": b.get("id"), "level": b.get("level", 1), "text": b.get("text")}
                     for b in blocks if b.get("role") == "heading"],
        "n_refs": sum(1 for b in blocks if b.get("role") == "ref_entry"),
        "summary": describe_state(state),
    }


def _diff(before: dict, after: dict) -> list[dict]:
    out: list[dict] = []
    for k in ("style", "meta"):
        if before.get(k) != after.get(k):
            out.append({"type": "doc", "id": k, "field": k,
                        "before": before.get(k), "after": after.get(k)})
    bmap = {str(b.get("id")): b for b in (before.get("blocks") or [])}
    amap = {str(b.get("id")): b for b in (after.get("blocks") or [])}
    for k in sorted(set(bmap) | set(amap)):
        if k not in bmap:
            out.append({"type": "blocks", "id": k, "change": "added", "after": amap[k]})
        elif k not in amap:
            out.append({"type": "blocks", "id": k, "change": "removed", "before": bmap[k]})
        elif bmap[k] != amap[k]:
            out.append({"type": "blocks", "id": k, "change": "updated",
                        "before": bmap[k], "after": amap[k]})
    if [b.get("id") for b in (before.get("blocks") or [])] != [
            b.get("id") for b in (after.get("blocks") or [])]:
        out.append({"type": "order", "id": "blocks", "change": "reordered"})
    return out


def _parse(action) -> dict:
    if isinstance(action, str):
        try:
            action = json.loads(action)
        except ValueError as ex:
            raise StateError(f"action 不是合法 JSON：{ex}") from ex
    if not isinstance(action, dict):
        raise StateError("action 必须是对象或 JSON 字符串。")
    return copy.deepcopy(action)


def _validate_block_payload(b: dict) -> None:
    role = str(b.get("role") or "")
    if role not in ROLES:
        raise StateError(f"不支持的块 role=`{role}`（可选：{'、'.join(ROLES)}）。")
    if role == "figure":
        if not (str(b.get("text") or "").strip() or str(b.get("src") or "").strip()):
            raise StateError("figure 块至少需要 src 或 text。")
    elif not str(b.get("text") or "").strip():
        raise StateError(f"{role} 块内容不能为空。")


def apply(action, path: str | Path = STATE_NAME, *,
          out_html: str | Path | None = None) -> dict:
    p = state_path(path)
    try:
        a = _parse(action)
    except StateError as ex:
        return _result(False, error=str(ex), next="发 {\"op\":\"guide\"} 查看口径。")
    op = str(a.pop("op", "") or "").strip()
    if op not in OPS:
        return _result(False, error=f"未知动作 `{op}`（支持：{'、'.join(OPS)}）",
                       ops=list(OPS))
    if a.get("state_path"):
        p = state_path(a.pop("state_path"))
    else:
        a.pop("state_path", None)

    present = p.exists()
    state = load(p)

    exp = a.pop("expected_revision", None)
    if exp is not None and present:
        try:
            exp_i = int(exp)
        except (TypeError, ValueError):
            return _result(False, op=op, error="expected_revision 不是整数",
                           revision=state.get("revision", 0))
        if exp_i != int(state.get("revision", 0)):
            return _result(False, op=op, error="REVISION_CONFLICT：排版状态已被改动",
                           current_revision=state.get("revision", 0),
                           expected_revision=exp_i)

    if op == "guide":
        return _result(True, op=op, guide=GUIDE, ops=list(OPS),
                       revision=state.get("revision", 0))
    if op == "catalog":
        return _result(True, op=op, catalog=catalog(),
                       revision=state.get("revision", 0))
    if op == "describe":
        return _result(True, op=op, present=present, revision=state.get("revision", 0),
                       summary=describe_state(state),
                       detail=describe_state(state, detailed=True),
                       scene=_scene_view(state))
    if op == "inspect":
        ids = {str(x) for x in (a.get("ids") or [])}
        if not ids:
            return _result(False, op=op, error="inspect 要给 ids 数组。")
        found = [copy.deepcopy(b) for b in state["blocks"] if str(b.get("id")) in ids]
        fids = {str(b.get("id")) for b in found}
        return _result(True, op=op, blocks=found, missing=sorted(ids - fids),
                       revision=state.get("revision", 0))
    if op == "query":
        fmt = str(a.pop("response_format", "concise") or "concise")
        return _result(True, op=op, present=present, state=copy.deepcopy(state),
                       state_path=str(p), revision=state.get("revision", 0),
                       summary=describe_state(state, detailed=(fmt == "detailed")),
                       scene=_scene_view(state))
    if op == "diagnose":
        if not state["blocks"]:
            return _result(False, op=op, error="当前排版台为空，先 import_markdown 或 add_block。")
        diag = _fix.diagnose(state)
        diag_ok = bool(diag.pop("ok", False))
        return _result(diag_ok, op=op, present=present,
                       revision=state.get("revision", 0), **diag)

    if op == "render":
        if not state["blocks"]:
            return _result(False, op=op, error="当前排版台为空，无法渲染。")
        dest = Path(out_html) if out_html else (
            Path(a["out"]) if a.get("out") else p.with_name(HTML_NAME))
        diag = _fix.diagnose(state)
        rep = _eng.render(state, dest, diagnostics=diag)
        rep_ok = bool(rep.pop("ok", False))
        return _result(rep_ok, op=op, present=present,
                       revision=state.get("revision", 0), diagnostics=diag,
                       scene=_scene_view(state), **rep)

    if op == "export":
        if not state["blocks"]:
            return _result(False, op=op, error="当前排版台为空，无法导出。")
        fmt = str(a.get("fmt") or "md").lower()
        out_p = a.get("out")
        if fmt == "md":
            rep = _eng.export_md(state, out_p or p.with_name(MD_NAME))
        elif fmt == "tex":
            rep = _eng.export_tex(state, out_p or p.with_name(TEX_NAME))
        elif fmt == "docx":
            rep = _eng.export_docx(state, out_p or p.with_name(DOCX_NAME))
        else:
            return _result(False, op=op, error=f"不支持的导出格式 `{fmt}`（可选：md / tex / docx）。")
        rep_ok = bool(rep.pop("ok", False))
        return _result(rep_ok, op=op, fmt=fmt,
                       revision=state.get("revision", 0), **rep)

    if op == "snapshot":
        label = str(a.get("label") or f"cp{len(state.get('checkpoints') or []) + 1}")
        draft = copy.deepcopy(state)
        draft["checkpoints"] = list(draft.get("checkpoints") or [])[-4:] + [{
            "id": label, "at_revision": int(draft.get("revision", 0)),
            "state": {k: copy.deepcopy(v) for k, v in draft.items() if k != "checkpoints"},
        }]
        draft["revision"] = int(state.get("revision", 0)) + 1
        rep = save(draft, p)
        if not rep.get("readback_equal"):
            return _result(False, op=op, error="快照写后读回不一致")
        back = load(p)
        return _result(True, op=op, checkpoint=label, revision=back["revision"],
                       checkpoints=[c["id"] for c in back["checkpoints"]])

    if op == "restore":
        cid = str(a.get("id") or "").strip()
        cps = state.get("checkpoints") or []
        hit = next((c for c in cps if str(c.get("id")) == cid), None)
        if hit is None:
            return _result(False, op=op, error=f"找不到检查点 `{cid}`",
                           checkpoints=[c.get("id") for c in cps])
        base = copy.deepcopy(hit.get("state") or empty())
        base["checkpoints"] = copy.deepcopy(cps)
        base["revision"] = int(state.get("revision", 0)) + 1
        rep = save(base, p)
        if not rep.get("readback_equal"):
            return _result(False, op=op, error="回滚写后读回不一致")
        back = load(p)
        return _result(True, op=op, restored=cid, revision=back["revision"],
                       diff=_diff(state, back), scene=_scene_view(back))

    if op == "batch":
        ops = a.get("ops")
        if not isinstance(ops, list) or not ops:
            return _result(False, op=op, error="batch 需要非空 ops 数组。")
        base = copy.deepcopy(state)
        tmp = p.with_name(p.stem + ".tx" + p.suffix)
        parking = p.with_name(p.stem + ".tx.last" + p.suffix)
        try:
            save(base, tmp)
            for sub in ops:
                r = apply(sub, tmp)
                if not r.get("ok"):
                    return _result(False, op=op, error="事务失败，盘上未改动",
                                   failed_op=sub.get("op"), reason=r.get("error"),
                                   rolled_back=True, revision=base.get("revision", 0))
            final = load(tmp)
            final["revision"] = int(base.get("revision", 0)) + 1
            w = save(final, tmp)
            if not w.get("readback_equal"):
                return _result(False, op=op, error="事务提交前读回不一致")
            os.replace(tmp, p)
            back = load(p)
        finally:
            if tmp.exists():
                try:
                    os.replace(tmp, parking)
                except OSError:
                    pass
        return _result(True, op=op, revision=back["revision"], ops_executed=len(ops),
                       diff=_diff(base, back), scene=_scene_view(back))

    # 单次修改操作
    draft = empty(a.get("style", state.get("style", "journal-cn"))) if op in ("new", "import_markdown") else copy.deepcopy(state)
    if op == "import_markdown":
        draft["checkpoints"] = copy.deepcopy(state.get("checkpoints") or [])
    changes: list[str] = []
    try:
        if op == "new":
            if a.get("style") and a["style"] not in STYLES:
                raise StateError(f"不支持的 style=`{a['style']}`")
            if isinstance(a.get("meta"), dict):
                draft["meta"] = dict(a["meta"])
            if isinstance(a.get("blocks"), list) and a["blocks"]:
                draft["blocks"] = _eng.assign_block_ids(list(a["blocks"]))
                _eng.validate(draft)
        elif op == "import_markdown":
            style = str(a.get("style") or state.get("style") or "journal-cn")
            if style not in STYLES:
                raise StateError(f"不支持的 style=`{style}`")
            md_txt = a.get("markdown")
            if md_txt is None and a.get("path"):
                src_p = Path(a["path"])
                if not src_p.is_absolute():
                    src_p = p.parent / src_p
                if not src_p.is_file():
                    raise StateError(f"找不到 Markdown 文件：{src_p}")
                md_txt = src_p.read_text(encoding="utf-8")
            if not str(md_txt or "").strip():
                raise StateError("import_markdown 需要提供非空 markdown 或 path。")
            parsed = _eng.parse_markdown(str(md_txt), style=style)
            draft["style"] = parsed["style"]
            draft["meta"] = parsed["meta"]
            draft["blocks"] = _eng.assign_block_ids(parsed["blocks"])
        elif op == "set_style":
            st = str(a.get("style") or "")
            if st not in STYLES:
                raise StateError(f"不支持的 style=`{st}`（可选：{'、'.join(STYLES)}）。")
            draft["style"] = st
        elif op == "set_meta":
            meta = dict(draft.get("meta") or {})
            for k in ("title", "authors", "affiliation", "abstract", "keywords"):
                if k in a:
                    meta[k] = str(a[k])
            draft["meta"] = meta
        elif op in ("add_block", "insert_block"):
            used = {str(b.get("id")) for b in draft["blocks"]}
            bid = str(a.get("id") or "").strip()
            if not bid:
                seq = 1
                while f"b{seq}" in used:
                    seq += 1
                bid = f"b{seq}"
            elif bid in used:
                raise StateError(f"块 id 重复：`{bid}`")
            blk = {"id": bid, "role": str(a.get("role") or "paragraph"),
                   "text": str(a.get("text") or "")}
            for opt_k in ("level", "src", "n", "unnumbered"):
                if opt_k in a:
                    blk[opt_k] = a[opt_k]
            _validate_block_payload(blk)
            if op == "add_block":
                draft["blocks"].append(blk)
            else:
                after_id = str(a.get("after") or "").strip()
                before_id = str(a.get("before") or "").strip()
                if after_id:
                    idx = next((i + 1 for i, b in enumerate(draft["blocks"])
                                if b.get("id") == after_id), None)
                    if idx is None:
                        raise StateError(f"找不到 after=`{after_id}`")
                    draft["blocks"].insert(idx, blk)
                elif before_id:
                    idx = next((i for i, b in enumerate(draft["blocks"])
                                if b.get("id") == before_id), None)
                    if idx is None:
                        raise StateError(f"找不到 before=`{before_id}`")
                    draft["blocks"].insert(idx, blk)
                else:
                    pos = int(a.get("index", len(draft["blocks"])))
                    draft["blocks"].insert(max(0, min(len(draft["blocks"]), pos)), blk)
        elif op == "set_block":
            bid = str(a.get("id") or "").strip()
            hit = next((b for b in draft["blocks"] if str(b.get("id")) == bid), None)
            if hit is None:
                raise StateError(f"找不到块 id=`{bid}`")
            for k in ("role", "text", "level", "src", "n", "unnumbered"):
                if k in a:
                    hit[k] = a[k]
            _validate_block_payload(hit)
        elif op == "move_block":
            bid = str(a.get("id") or "").strip()
            idx = next((i for i, b in enumerate(draft["blocks"])
                        if str(b.get("id")) == bid), None)
            if idx is None:
                raise StateError(f"找不到块 id=`{bid}`")
            blk = draft["blocks"].pop(idx)
            if "after" in a:
                tidx = next((i + 1 for i, b in enumerate(draft["blocks"])
                             if b.get("id") == a["after"]), None)
                if tidx is None:
                    raise StateError(f"找不到 after=`{a['after']}`")
                draft["blocks"].insert(tidx, blk)
            elif "before" in a:
                tidx = next((i for i, b in enumerate(draft["blocks"])
                             if b.get("id") == a["before"]), None)
                if tidx is None:
                    raise StateError(f"找不到 before=`{a['before']}`")
                draft["blocks"].insert(tidx, blk)
            else:
                pos = int(a.get("to_index", len(draft["blocks"])))
                draft["blocks"].insert(max(0, min(len(draft["blocks"]), pos)), blk)
        elif op == "remove_block":
            bid = str(a.get("id") or "").strip()
            kept = [b for b in draft["blocks"] if str(b.get("id")) != bid]
            if len(kept) == len(draft["blocks"]):
                raise StateError(f"找不到块 id=`{bid}`")
            draft["blocks"] = kept
        elif op == "auto_fix":
            if not draft["blocks"]:
                raise StateError("当前排版台为空，无法执行 auto_fix。")
            draft, changes = _fix.auto_fix(
                draft,
                fix_citations=bool(a.get("fix_citations", True)),
                fix_chapters=bool(a.get("fix_chapters", True)),
                fix_captions=bool(a.get("fix_captions", True)),
                fix_refs=bool(a.get("fix_refs", True)),
            )
            if not changes:
                return _result(True, op=op, changed=False, changes=[],
                               revision=state.get("revision", 0),
                               diagnostics=_fix.diagnose(state),
                               scene=_scene_view(state),
                               next="未发现可自动修复的格式问题（已幂等）。")
    except (StateError, _eng.TypesetError) as ex:
        return _result(False, op=op, error=str(ex), present=present, state_path=str(p))

    draft["revision"] = int(state.get("revision", 0)) + 1 if present else 1
    rep = save(draft, p)
    if not rep.get("ok") or not rep.get("readback_equal"):
        return _result(False, op=op, error="写后读回不一致", save=rep)
    back = load(p)
    d = _diff(state, back)
    res = _result(True, op=op, present=present, state_path=str(p),
                  revision=back["revision"], diff=d, scene=_scene_view(back),
                  readback_equal=True,
                  next="可继续增量改块，发 diagnose 检查体例，或 render/export 交付。")
    if op == "auto_fix":
        res["changed"] = True
        res["changes"] = changes
        res["diagnostics"] = _fix.diagnose(back)
    return res


class Typesetter:
    """面向对象封装（绑定工作目录）。"""

    def __init__(self, root: str | Path = ".", state_name: str = STATE_NAME):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / state_name

    def apply(self, action: dict | str) -> dict:
        return apply(action, self.state_path, out_html=self.root / HTML_NAME)

    @property
    def state(self) -> dict:
        return load(self.state_path)

# -*- coding: utf-8 -*-
"""aiwriter · 交互式全流程写作工作台可视化（写作台.html，零第三方依赖）。"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

HTML_NAME = "写作台.html"
MANUSCRIPT_NAME = "稿件.md"


def render_html(state: dict, status_rep: dict, verify_rep: dict | None = None,
                out_html: str | Path = HTML_NAME,
                compiled_md: str = "",
                diag_rep: dict | None = None) -> dict[str, Any]:
    title = str((state.get("front_matter") or {}).get("title") or state.get("title") or "AI 写作工作台")
    mode = str(state.get("mode") or "review")
    rev = int(state.get("revision") or 0)
    target_chars = int(state.get("target_chars") or 3000)

    pipeline = status_rep.get("workflow_pipeline") or status_rep.get("stages") or []
    nxt = status_rep.get("next_action") or {}
    outline_frozen = bool(status_rep.get("outline_frozen") or state.get("outline_frozen"))
    figures_map = state.get("figures") or {}
    tables_map = state.get("tables") or {}
    stage_cards = "".join(
        f"<div class='st-card {'done' if s.get('done') else 'todo'}' data-stage='{html.escape(str(s.get('id', '')))}'>"
        f"<div class='st-name'>{html.escape(str(s.get('label', s.get('id'))))}</div>"
        f"<div class='st-stat'>{'就绪' if s.get('done') else '待补'} · {html.escape(str(s.get('detail', '')))}</div>"
        f"</div>"
        for s in pipeline
    )

    pool = state.get("pool") or []
    pool_by_id = {str(e.get("doc_id") or "").strip().lower(): e for e in pool}
    pool_rows_list = []
    for e in pool[:80]:
        ft = e.get("fulltext") or {}
        dl_st = str(ft.get("download_status") or ("downloaded" if ft.get("ok") else "pending"))
        mm = e.get("multimodal_kb") or {}
        mm_tag = (
            f"文{len(mm.get('sections') or [])} 表{len(mm.get('tables') or [])} 图{len(mm.get('figures') or [])} 标{len(mm.get('metrics') or [])}"
            if mm.get("ok") else "未建库"
        )
        verdict = str((e.get("screening") or {}).get("verdict") or "unscreened")
        pool_rows_list.append(
            f"<tr data-verdict='{html.escape(verdict)}'>"
            f"<td><code>{html.escape(str(e.get('doc_id')))}</code></td>"
            f"<td>{html.escape(str(e.get('title') or '（无标题）')[:42])}</td>"
            f"<td><span class='vpill {html.escape(verdict)}'>{html.escape(verdict)}</span></td>"
            f"<td>{'已下载' if (dl_st == 'downloaded' or ft.get('ok')) else html.escape(dl_st)}</td>"
            f"<td>{html.escape(mm_tag)}</td>"
            f"<td>{len(e.get('cards') or [])}</td></tr>"
        )
    pool_rows = "".join(pool_rows_list)

    sections = state.get("sections") or {}
    outline = state.get("outline") or []
    sec_rows = []
    chapter_payload = []
    total_chars = 0
    for ch in outline:
        cid = str(ch.get("cid") or "")
        sec = sections.get(cid) or {}
        content = str(sec.get("content") or "")
        chars = len(content)
        total_chars += chars
        tgt = int(ch.get("target_chars") or 0)
        pct = min(100, round(chars / tgt * 100)) if tgt > 0 else (100 if chars else 0)
        ch_figs = [
            f for fid, f in figures_map.items()
            if str(f.get("cid") or "") == cid or fid in (ch.get("figure_ids") or [])
        ]
        pol_tag = " · 已润色" if sec.get("polished") else ""
        sec_rows.append(
            f"<button type='button' class='sec-row' data-cid='{html.escape(cid)}'>"
            f"<div class='sec-head'><b>{html.escape(cid)} {html.escape(str(ch.get('title') or ''))}</b>"
            f"<span>{chars} / {tgt or '-'} 字 · 文献 {len(ch.get('doc_ids') or [])} · 图表 {len(ch_figs)}{pol_tag}</span></div>"
            f"<div class='bar'><div class='fill' style='width:{pct}%'></div></div>"
            f"</button>"
        )
        cards_for_ch = []
        for did in (ch.get("doc_ids") or []):
            ent = pool_by_id.get(str(did).strip().lower())
            if ent:
                for c in (ent.get("cards") or []):
                    cards_for_ch.append({
                        "doc_id": ent.get("doc_id"),
                        "page": c.get("page"),
                        "claim": c.get("claim"),
                        "quote": c.get("quote"),
                        "modality": c.get("modality") or "text",
                        "verified": bool(c.get("quote_in_fulltext")),
                    })
        chapter_payload.append({
            "cid": cid,
            "title": str(ch.get("title") or ""),
            "target_chars": tgt,
            "doc_ids": ch.get("doc_ids") or [],
            "figure_ids": ch.get("figure_ids") or [],
            "figures": ch_figs,
            "required_info": ch.get("required_info") or ch.get("key_points") or [],
            "key_points": ch.get("key_points") or ch.get("required_info") or [],
            "polished": bool(sec.get("polished")),
            "content": content,
            "issues": sec.get("issues") or [],
            "cards": cards_for_ch,
        })

    gaps = status_rep.get("gaps") or []
    gap_html = "".join(
        f"<li><b>{html.escape(str(g.get('code')))}</b>：{html.escape(str(g.get('detail')))}</li>"
        for g in gaps[:16]
    ) or "<li>当前阶段无缺口</li>"

    v_html = ""
    if verify_rep:
        v_items = verify_rep.get("gaps") or []
        v_html = (
            "<div class='card'><h3>五连核对结论</h3>"
            f"<p>状态：<b>{'通过' if verify_rep.get('ok') else '存在缺口'}</b>"
            f" · 覆盖：{verify_rep.get('n_links_ok', 0)}/5 环</p>"
            + "".join(f"<div class='gap-item'>[{html.escape(g['code'])}] {html.escape(g['detail'])}</div>"
                      for g in v_items[:16])
            + "</div>"
        )

    diag_html = ""
    if diag_rep:
        d_cnt = diag_rep.get("counts") or {}
        d_items = diag_rep.get("findings") or []
        diag_html = (
            "<div class='card' id='awDiagCard'><h3>五维体检报告 "
            f"<span class='sub'>critical {d_cnt.get('critical', 0)} · major {d_cnt.get('major', 0)} · minor {d_cnt.get('minor', 0)}</span></h3>"
            + ("".join(
                f"<div class='gap-item'><b>[{html.escape(str(f.get('severity', '')))}/{html.escape(str(f.get('dimension', '')))}]</b> "
                f"<code>{html.escape(str(f.get('location', '')))}</code> · {html.escape(str(f.get('detail', '')))} "
                f"<span class='sub'>（建议：{html.escape(str(f.get('fix', '')))}）</span></div>"
                for f in d_items[:20]
            ) or "<p class='sub'>五维体检全部通过，未见问题。</p>")
            + "</div>"
        )

    tables_html = ""
    if tables_map:
        tbl_rows = "".join(
            f"<tr><td><code>{html.escape(str(tid))}</code></td>"
            f"<td><code>{html.escape(str(t.get('cid', '')))}</code></td>"
            f"<td>{html.escape(str(t.get('caption', '')))}</td>"
            f"<td>{len(t.get('headers') or [])} 列 × {len(t.get('rows') or [])} 行</td></tr>"
            for tid, t in list(tables_map.items())[:30]
        )
        tables_html = (
            f"<div class='card' id='awTablesCard'><h3>结构化三线表台账 <span class='sub'>({len(tables_map)} 张)</span></h3>"
            f"<table><thead><tr><th>tab_id</th><th>章节</th><th>表题</th><th>规模</th></tr></thead>"
            f"<tbody>{tbl_rows}</tbody></table></div>"
        )

    studio_data_json = json.dumps({
        "title": title,
        "revision": rev,
        "chapters": chapter_payload,
        "tables": list(tables_map.values()),
        "compiled_md": compiled_md or "",
        "next_action": nxt,
    }, ensure_ascii=False).replace("</", "<\\/")

    md_section = (
        f"<div class='card'><h3>成稿预览 <span class='sub'>({len(compiled_md)} 字符)</span>"
        f"<button type='button' class='mini-btn' id='awDlMdBtn'>下载 稿件.md</button></h3>"
        f"<pre id='awMdPre'>{html.escape(compiled_md)}</pre></div>"
        if compiled_md else ""
    )

    doc_html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{html.escape(title)} · aiwriter</title>
<style>
  :root {{ --paper:#F4F6F8; --card:#FFFFFF; --ink:#1F1F1F; --muted:#5F6368;
           --line:#E2E6ED; --accent:#0B57D0; --good:#137333; --bad:#B31412; --warn:#B06000; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; background:var(--paper); color:var(--ink); }}
  header {{ position:sticky; top:0; z-index:10; background:rgba(255,255,255,0.92); backdrop-filter:blur(8px);
            color:var(--ink); border-bottom:1px solid var(--line); padding:10px 20px;
            display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; font-size:13px; }}
  .h-acts {{ display:flex; align-items:center; gap:8px; flex-wrap:wrap; font-size:12px; }}
  .h-btn,.mini-btn {{ border:1px solid #DADCE0; background:#FFFFFF; color:var(--ink);
                      border-radius:8px; padding:5px 11px; font-size:12px; cursor:pointer; font-family:inherit; }}
  .h-btn:hover,.mini-btn:hover {{ background:#F1F3F4; border-color:#BDC1C6; }}
  .mini-btn {{ margin-left:6px; }}
  .mini-btn.pri {{ background:#18181B; color:#FFFFFF; border-color:#18181B; }}
  .mini-btn.pri:hover {{ opacity:0.9; background:#18181B; }}
  .wrap {{ max-width:1280px; margin:18px auto; padding:0 18px 32px; display:flex; flex-direction:column; gap:14px; }}
  .stages {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(135px,1fr)); gap:10px; }}
  .st-card {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:11px 12px; }}
  .st-card.done {{ border-color:#A8DAB5; background:#F2FAF4; }}
  .st-name {{ font-weight:500; font-size:12.5px; }}
  .st-stat {{ font-size:11.5px; color:var(--muted); margin-top:4px; }}
  .grid {{ display:grid; grid-template-columns:1fr 1.2fr; gap:14px; }}
  @media (max-width:960px) {{ .grid {{ grid-template-columns:1fr; }} }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:16px; padding:16px; }}
  .card h3 {{ margin:0 0 12px 0; font-size:14px; font-weight:500; display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:6px; }}
  .sub {{ font-weight:400; font-size:12px; color:var(--muted); }}
  table {{ width:100%; border-collapse:collapse; font-size:12px; }}
  th {{ color:var(--muted); font-weight:500; font-size:11.5px; }}
  th, td {{ border-bottom:1px solid #F1F3F4; padding:7px 8px; text-align:left; }}
  .sec-row {{ width:100%; text-align:left; background:#F8F9FA; border:1px solid transparent; border-radius:10px;
              padding:9px 11px; margin-bottom:7px; cursor:pointer; font-family:inherit; }}
  .sec-row:hover {{ background:#F1F3F4; }}
  .sec-row.sel {{ border-color:var(--accent); background:rgba(11,87,208,0.06); }}
  .sec-head {{ display:flex; justify-content:space-between; font-size:12.5px; margin-bottom:5px; }}
  .bar {{ height:5px; background:#E8EAED; border-radius:999px; overflow:hidden; }}
  .fill {{ height:100%; background:var(--accent); }}
  .gap-item {{ font-size:12px; color:var(--bad); padding:3px 0; }}
  .ev-item {{ border:1px solid var(--line); border-radius:10px; padding:9px 11px; margin-bottom:8px; font-size:12px; background:#F8F9FA; }}
  .badge {{ font-size:11px; padding:2px 8px; border-radius:999px; margin-left:6px; font-weight:500; }}
  .badge.ok {{ background:#E6F4EA; color:var(--good); }}
  .badge.warn {{ background:#FEF7E0; color:var(--warn); }}
  .vpill {{ font-size:11px; padding:2px 7px; border-radius:999px; }}
  .vpill.include {{ background:#E6F4EA; color:var(--good); }}
  .vpill.exclude {{ background:#FCE8E6; color:var(--bad); }}
  .vpill.unscreened {{ background:#F1F3F4; color:var(--muted); }}
  textarea.sec-ed {{ width:100%; min-height:150px; border:1px solid var(--line); border-radius:12px; padding:10px 12px;
                     font-family:inherit; font-size:13px; line-height:1.65; margin:8px 0; resize:vertical; background:#F8F9FA; }}
  textarea.sec-ed:focus {{ outline:2px solid var(--accent); background:#FFFFFF; }}
  pre {{ background:#F8F9FA; border:1px solid #F1F3F4; padding:12px; border-radius:10px; font-size:12px; white-space:pre-wrap; max-height:420px; overflow:auto; }}
  .srv-msg {{ font-size:11.5px; color:var(--muted); margin-top:6px; }}
</style>
</head>
<body>
<header>
  <div><b>{html.escape(title)}</b> · {html.escape(mode)} · rev {rev} · 总字数 {total_chars}/{target_chars} · 文献池 {len(pool)} 篇 · 图表 {len(figures_map)} 个 · 三线表 {len(tables_map)} 张
    <span class="badge {'ok' if outline_frozen else 'warn'}">{'大纲已冻结' if outline_frozen else '大纲未冻结'}</span>
  </div>
  <div class="h-acts">
    <span id="awModePill">静态工作台</span>
    <button type="button" class="h-btn" id="awPolishBtn">全文润色</button>
    <button type="button" class="h-btn" id="awAssembleBtn">拼装成稿</button>
    <button type="button" class="h-btn" id="awVerifyBtn">检验</button>
    <button type="button" class="h-btn" id="awCompileBtn">编译导出</button>
  </div>
</header>
<div class="wrap">
  <section class="stages">{stage_cards}</section>
  <div class="grid">
    <div class="card">
      <h3>大纲与分章起草进度</h3>
      <div id="awChList">{"".join(sec_rows) or "<p>尚未设定大纲</p>"}</div>
      <div class="srv-msg" id="awSrvMsg">点击左侧章节可查看绑定精读卡与草稿正文。</div>
    </div>
    <div class="card">
      <h3>章节工作区 <span class="sub" id="awChTitle">未选章节</span></h3>
      <div id="awChEvidence"></div>
      <textarea class="sec-ed" id="awChEditor" placeholder="选择章节后可编辑草稿，并保存（实时服务）或复制 write_section 指令…"></textarea>
      <div>
        <button type="button" class="mini-btn pri" id="awSaveSecBtn">保存本章节</button>
        <button type="button" class="mini-btn" id="awCopySecBtn">复制 write_section 指令</button>
      </div>
    </div>
  </div>
  <div class="grid">
    <div class="card">
      <h3>当前缺口与下一步</h3>
      <p><b>推荐动作：</b><code>{html.escape(str(nxt.get('op') or 'none'))}</code>
      — {html.escape(str(nxt.get('reason') or ''))}</p>
      <ul>{gap_html}</ul>
    </div>
    {v_html or "<div class='card'><h3>五连核对结论</h3><p class='sub'>待运行 verify</p></div>"}
  </div>
  {diag_html}
  {tables_html}
  <div class="card">
    <h3>文献池与筛选台账
      <span>
        <button type="button" class="mini-btn" data-flt="all">全部</button>
        <button type="button" class="mini-btn" data-flt="include">已纳入</button>
        <button type="button" class="mini-btn" data-flt="exclude">已排除</button>
        <button type="button" class="mini-btn" data-flt="unscreened">待筛</button>
      </span>
    </h3>
    <table id="awPoolTbl"><thead><tr><th>doc_id</th><th>标题</th><th>筛选</th><th>下载</th><th>多模态知识库</th><th>精读卡</th></tr></thead>
    <tbody>{pool_rows or "<tr><td colspan='6'>空文献池</td></tr>"}</tbody></table>
  </div>
  {md_section}
</div>
<script>
const AW = {studio_data_json};
let AW_LIVE = false, CUR_CID = "";
function awMsg(t) {{ const el = document.getElementById("awSrvMsg"); if (el) el.textContent = t; }}
async function awAct(payload) {{
  if (!AW_LIVE) {{
    const j = JSON.stringify(payload);
    if (navigator.clipboard) navigator.clipboard.writeText(j).catch(() => {{}});
    awMsg("静态模式已复制 AI 指令：" + j.slice(0, 140));
    return;
  }}
  try {{
    const r = await fetch("/act", {{method:"POST", headers:{{"Content-Type":"application/json"}}, body:JSON.stringify(payload)}});
    const d = await r.json();
    awMsg(d.ok ? (d.op + " 完成") : ("失败：" + (d.error || "")));
    if (d.ok && ["write_section","patch_section","polish_section","polish_manuscript","assemble","compile","freeze_outline","register_figure"].includes(payload.op)) {{
      await fetch("/render", {{method:"POST", headers:{{"Content-Type":"application/json"}}, body:"{{}}"}});
      location.reload();
    }}
  }} catch (ex) {{ awMsg("服务异常：" + ex.message); }}
}}
function selectCh(cid) {{
  CUR_CID = cid;
  document.querySelectorAll(".sec-row").forEach(b => b.classList.toggle("sel", b.dataset.cid === cid));
  const ch = (AW.chapters || []).find(c => c.cid === cid);
  if (!ch) return;
  document.getElementById("awChTitle").textContent = ch.cid + " " + ch.title + "（绑定：" + ((ch.doc_ids || []).join(", ") || "无") + "）";
  document.getElementById("awChEditor").value = ch.content || "";
  const ev = document.getElementById("awChEvidence");
  const reqInfo = (ch.required_info || []).length
    ? "<div class='ev-item'><b>大纲规定必写信息：</b>" + (ch.required_info || []).map(x => String(x).replace(/</g,"&lt;")).join("；") + "</div>"
    : "";
  const chFigs = (ch.figures || []).length
    ? "<div class='ev-item'><b>已登记先导图表：</b>" + (ch.figures || []).map(f => "[" + f.kind + ":" + f.fig_id + "] " + String(f.caption || "").replace(/</g,"&lt;")).join("；") + "</div>"
    : "";
  const cards = (ch.cards || []).map(c =>
    "<div class='ev-item'><b>[" + c.doc_id + "] p." + (c.page || "?") + " · " + (c.modality || "text") + "</b>"
    + "<span class='badge " + (c.verified ? "ok'>原文核真" : "warn'>未命中原文") + "</span>"
    + "<div>论断：" + String(c.claim || "").replace(/</g,"&lt;") + "</div>"
    + (c.quote ? "<div style='color:#6D655C'>摘录：「" + String(c.quote).replace(/</g,"&lt;") + "」</div>" : "")
    + "</div>"
  ).join("");
  const iss = (ch.issues || []).map(i => "<div class='gap-item'>[" + i.code + "] " + i.detail + "</div>").join("");
  ev.innerHTML = reqInfo + chFigs + iss + (cards || "<div class='sub'>本章暂无绑定精读卡（可先 analyze_multimodal / add_cards / evidence_pack）</div>");
}}
document.querySelectorAll(".sec-row").forEach(b => b.onclick = () => selectCh(b.dataset.cid));
if (AW.chapters && AW.chapters.length) selectCh(AW.chapters[0].cid);
document.querySelectorAll("[data-flt]").forEach(b => b.onclick = () => {{
  const v = b.dataset.flt;
  document.querySelectorAll("#awPoolTbl tbody tr").forEach(tr => {{
    tr.style.display = (v === "all" || tr.dataset.verdict === v) ? "" : "none";
  }});
}});
document.getElementById("awPolishBtn").onclick = () => awAct({{op:"polish_manuscript"}});
document.getElementById("awAssembleBtn").onclick = () => awAct({{op:"assemble"}});
document.getElementById("awVerifyBtn").onclick = () => awAct({{op:"verify"}});
document.getElementById("awCompileBtn").onclick = () => awAct({{op:"compile"}});
document.getElementById("awSaveSecBtn").onclick = () => {{
  if (!CUR_CID) return awMsg("请先选择章节");
  awAct({{op:"write_section", cid:CUR_CID, content:document.getElementById("awChEditor").value}});
}};
document.getElementById("awCopySecBtn").onclick = () => {{
  if (!CUR_CID) return awMsg("请先选择章节");
  const j = JSON.stringify({{op:"write_section", cid:CUR_CID, content:document.getElementById("awChEditor").value}});
  if (navigator.clipboard) navigator.clipboard.writeText(j).catch(() => {{}});
  awMsg("已复制章节起草指令");
}};
const dlBtn = document.getElementById("awDlMdBtn");
if (dlBtn) dlBtn.onclick = () => {{
  const blob = new Blob([AW.compiled_md || ""], {{type:"text/markdown;charset=utf-8"}});
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "稿件.md"; a.click();
}};
if (location.protocol.startsWith("http")) {{
  fetch("/health").then(r => r.json()).then(d => {{
    if (d && d.tool === "aiwriter") {{
      AW_LIVE = true;
      document.getElementById("awModePill").textContent = "实时写作台 rev=" + (d.revision || 0);
    }}
  }}).catch(() => {{}});
}}
</script>
</body>
</html>
"""
    p = Path(out_html)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(doc_html, encoding="utf-8", newline="\n")
    back = p.read_text(encoding="utf-8")
    return {
        "ok": back == doc_html and "<html" in back,
        "html": str(p),
        "bytes": p.stat().st_size,
        "readback_equal": back == doc_html,
    }

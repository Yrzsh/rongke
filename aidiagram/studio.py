# -*- coding: utf-8 -*-
"""AI 机制图独立包 · 交互式可视化工作台（机制图.html）与可选质量门桥接。

类比 Origin / PowerPoint 的可视化台面：
  · AI 读写结构化状态（`机制图.json`）与诊断回执；
  · 人（或浏览器代理）打开 `机制图.html` 直接看渲染效果、点击查看节点/边 ID、
    查看工艺审计 6 条规则与物理版面字号账，并可直接导出 SVG。

纯标准库，零 CDN、零前端构建；`rongke.svgq` / `rongke.svgmeasure` 为可选增强，
独立运行时如实标注 `standalone-basic`，绝不冒充已过七道门。
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from . import craft as _craft
from . import engine as _engine
from . import pathway as _pathway
from .svg import inspect_svg

HTML_NAME = "机制图.html"
SVG_NAME = "机制图.svg"


def audit_svg_gates(svg_path: str | Path, layout: dict | str | Path | None = None,
                    *, try_browser: bool = False) -> dict[str, Any]:
    """运行 SVG 质量门。若环境中存在 rongke.svgq 则复用七道门，否则如实降级为独立基础自检。"""
    sp = Path(svg_path)
    basic = inspect_svg(sp)
    try:
        from rongke import svgq as _sq
        measured = None
        if try_browser:
            try:
                from rongke import svgmeasure as _sm
                measured = _sm.measure(sp)
            except Exception as ex:                        # noqa: BLE001
                measured = {"ok": False, "error": f"{type(ex).__name__}: {ex}",
                            "boxes": []}
        else:
            measured = {"ok": False, "error": "快速模式跳过浏览器实测", "boxes": []}
        q = _sq.audit_svg(sp, layout=layout, measured=measured)
        return {
            "tier": q.get("tier"),
            "gates": {g["name"]: g["verdict"] for g in (q.get("gates") or [])},
            "blocking": q.get("blocking") or [],
            "fix_before_delivery": q.get("fix_before_delivery") or [],
            "not_auditable": q.get("not_auditable") or [],
            "summary": q.get("summary") or "",
            "basic_checks": basic,
        }
    except ImportError:
        return {
            "tier": "standalone-basic",
            "gates": {
                "xml_parsable": "PASS" if basic.get("xml_parsable") else "FAIL",
                "has_viewbox": "PASS" if basic.get("has_viewbox") else "FAIL",
                "marks_in_viewbox": "PASS" if basic.get("marks_in_viewbox") else "FAIL",
                "cjk_font_stack_ok": "PASS" if basic.get("cjk_font_stack_ok") else "FAIL",
                "no_external_refs": "PASS" if basic.get("no_external_refs") else "FAIL",
            },
            "blocking": [k for k, v in basic.items() if not v],
            "fix_before_delivery": [],
            "not_auditable": ["font_size_floor", "contrast", "text_containment",
                              "collision", "glyph_coverage"],
            "summary": "独立模式结构自检完成（未挂载 rongke.svgq / 浏览器实测）。",
            "basic_checks": basic,
        }


def render_html(state: dict, svg_path: str | Path,
                out_html: str | Path | None = None,
                *, craft_rep: dict | None = None,
                gate_rep: dict | None = None,
                render_rep: dict | None = None) -> dict[str, Any]:
    """生成自包含交互式工作台 `机制图.html`，写后读回校验。"""
    sp = Path(svg_path)
    hp = Path(out_html) if out_html else sp.with_name(HTML_NAME)
    svg_text = sp.read_text(encoding="utf-8") if sp.is_file() else ""
    if craft_rep is None:
        lp = sp.with_suffix(".layout.json")
        if lp.is_file():
            try:
                craft_rep = _craft.audit(json.loads(lp.read_text(encoding="utf-8")))
            except Exception:                                  # noqa: BLE001
                craft_rep = {"ok": None, "items": [], "suggested_ops": [], "metrics": {}}
        else:
            craft_rep = {"ok": None, "items": [], "suggested_ops": [], "metrics": {}}
    if gate_rep is None and sp.is_file():
        lp = sp.with_suffix(".layout.json")
        gate_rep = audit_svg_gates(sp, layout=lp if lp.is_file() else None)

    mode = str(state.get("mode") or "diagram")
    title = str(state.get("title") or "AI 机制图工作台")
    rev = int(state.get("revision") or 0)
    direction = str(state.get("direction") or "LR")
    width_mm = float(state.get("width_mm") or 180.0)
    nodes = state.get("nodes") or []
    edges = state.get("edges") or []
    groups = state.get("groups") or []
    panels = state.get("panels") or []
    elements = state.get("elements") or []
    relations = state.get("relations") or []
    legend = state.get("legend") or []
    checkpoints = [c.get("id") for c in (state.get("checkpoints") or [])]

    fit = (render_rep or {}).get("fit") or {}
    placed = fit.get("placed") or {}
    fit_html = ""
    if placed:
        req = placed.get("required_1to1_mm") or [0, 0]
        pt = placed.get("body_pt_if_placed", "?")
        fit_html = (f"<div class='meta-row'><span>1:1 物理尺寸</span><b>{req[0]} × {req[1]} mm</b></div>"
                    f"<div class='meta-row'><span>按 {width_mm:g}mm 摆入字号</span>"
                    f"<b class='{'bad' if isinstance(pt, (int, float)) and pt < 5.0 else 'good'}'>{pt} pt</b></div>")

    craft_ok = craft_rep.get("ok")
    craft_badge = ("<span class='badge good'>工艺通过</span>" if craft_ok is True
                   else "<span class='badge bad'>工艺待修</span>" if craft_ok is False
                   else "<span class='badge'>未审计</span>")
    craft_rows = []
    for it in (craft_rep.get("items") or []):
        lv = it.get("level", "INFO")
        cls = "good" if lv == "PASS" else ("bad" if lv == "FAIL" else "warn")
        fix = f"<div class='fix'>修法：{html.escape(it['fix'])}</div>" if it.get("fix") and lv != "PASS" else ""
        craft_rows.append(
            f"<div class='item'>"
            f"<span class='tag {cls}'>{html.escape(lv)}</span> "
            f"<b>{html.escape(it.get('id', ''))} {html.escape(it.get('name', ''))}</b>"
            f"<div class='detail'>{html.escape(it.get('detail', ''))}</div>{fix}</div>")

    sugg_ops = craft_rep.get("suggested_ops") or []
    sugg_html = ""
    if sugg_ops:
        sugg_html = (
            "<div class='card'><h3>可执行建议指令 (suggested_ops)</h3>"
            f"<pre class='code'>{html.escape(json.dumps(sugg_ops, ensure_ascii=False, indent=2))}</pre></div>"
        )

    gate_rows = []
    for gname, gverd in ((gate_rep or {}).get("gates") or {}).items():
        cls = "good" if gverd == "PASS" else ("bad" if gverd == "FAIL" else "warn")
        gate_rows.append(
            f"<div class='meta-row'><span>{html.escape(gname)}</span>"
            f"<span class='tag {cls}'>{html.escape(str(gverd))}</span></div>")

    if mode == "pathway":
        inv_html = (
            f"<div class='meta-row'><span>panels / elements / relations</span>"
            f"<b>{len(panels)} / {len(elements)} / {len(relations)}</b></div>"
            + "".join(
                f"<div class='inv-row'><code>{html.escape(str(e.get('id')))}</code> "
                f"<span>[{html.escape(str(e.get('kind')))}]</span> "
                f"{html.escape(str(e.get('label') or ''))}</div>"
                for e in elements[:30])
        )
    else:
        inv_html = (
            f"<div class='meta-row'><span>nodes / edges / groups / panels</span>"
            f"<b>{len(nodes)} / {len(edges)} / {len(groups)} / {len(panels)}</b></div>"
            + "".join(
                f"<div class='inv-row'><code>{html.escape(str(n.get('id')))}</code> "
                f"<span>[{html.escape(str(n.get('icon') or n.get('kind')))}]</span> "
                f"{html.escape(str(n.get('label') or ''))}</div>"
                for n in nodes[:24])
            + "".join(
                f"<div class='inv-row edge'><code>{html.escape(str(e.get('eid') or ''))}</code> "
                f"{html.escape(str(e.get('from')))} → {html.escape(str(e.get('to')))} "
                f"<span>({html.escape(str(e.get('kind')))})</span> "
                f"{html.escape(str(e.get('label') or ''))}</div>"
                for e in edges[:24])
        )

    state_json = json.dumps({
        "title": title, "mode": mode, "revision": rev,
        "direction": direction, "width_mm": width_mm,
        "checkpoints": checkpoints, "legend": legend,
    }, ensure_ascii=False).replace("</", "<\\/")

    doc_html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{html.escape(title)} · AI 机制图工作台</title>
<style>
  :root {{
    --paper: #F4F6F8; --panel: #FFFFFF; --ink: #1F1F1F; --muted: #5F6368;
    --line: #E2E6ED; --accent: #0B57D0; --good: #137333; --bad: #B31412; --warn: #B06000;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
         background: var(--paper); color: var(--ink); display: flex; flex-direction: column; min-height: 100vh; }}
  header {{ display: flex; align-items: center; justify-content: space-between;
            padding: 10px 20px; border-bottom: 1px solid var(--line); background: var(--panel); }}
  header h1 {{ margin: 0; font-size: 15px; font-weight: 500; display: flex; align-items: center; gap: 8px; }}
  .toolbar {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
  button {{ border: 1px solid #DADCE0; background: #FFFFFF; color: var(--ink);
            padding: 5px 11px; border-radius: 8px; cursor: pointer; font-size: 12px; font-family: inherit; }}
  button:hover {{ background: #F1F3F4; border-color: #BDC1C6; }}
  main {{ display: grid; grid-template-columns: 1fr 380px; flex: 1; min-height: 0; }}
  @media (max-width: 960px) {{ main {{ grid-template-columns: 1fr; }} }}
  .stage {{ padding: 18px; display: flex; flex-direction: column; gap: 12px; overflow: auto; }}
  .viewport {{ background: #FFFFFF; border: 1px solid var(--line); border-radius: 16px;
               padding: 18px; min-height: 420px; display: flex; align-items: center; justify-content: center;
               overflow: auto; }}
  #svg-wrap {{ transform-origin: center center; transition: transform 0.12s ease; max-width: 100%; }}
  #svg-wrap svg {{ max-width: 100%; height: auto; display: block; }}
  .inspector-bar {{ background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
                    padding: 9px 14px; font-size: 12px; color: var(--muted); }}
  aside {{ border-left: 1px solid var(--line); background: #F8F9FA; padding: 16px; overflow: auto;
           display: flex; flex-direction: column; gap: 12px; }}
  .card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 14px; }}
  .card h3 {{ margin: 0 0 10px 0; font-size: 13px; font-weight: 500; display: flex; justify-content: space-between; align-items: center; }}
  .meta-row {{ display: flex; justify-content: space-between; font-size: 12px; padding: 4px 0; border-bottom: 1px solid #F1F3F4; }}
  .badge {{ font-size: 11px; padding: 2px 9px; border-radius: 999px; background: #F1F3F4; color: var(--muted); }}
  .badge.good {{ background: #E6F4EA; color: var(--good); }}
  .badge.bad {{ background: #FCE8E6; color: var(--bad); }}
  .tag {{ font-size: 10.5px; padding: 2px 7px; border-radius: 999px; font-weight: 500; }}
  .tag.good {{ background: #E6F4EA; color: var(--good); }}
  .tag.bad {{ background: #FCE8E6; color: var(--bad); }}
  .tag.warn {{ background: #FEF7E0; color: var(--warn); }}
  .item {{ padding: 7px 0; border-bottom: 1px solid #F1F3F4; font-size: 12px; }}
  .item:last-child {{ border-bottom: none; }}
  .detail {{ color: var(--muted); margin-top: 2px; }}
  .fix {{ color: var(--accent); margin-top: 2px; }}
  .inv-row {{ font-size: 12px; padding: 4px 0; border-bottom: 1px solid #F1F3F4; }}
  .inv-row code {{ background: #F1F3F4; padding: 2px 5px; border-radius: 6px; color: #18181B; }}
  .inv-row span {{ color: var(--muted); font-size: 11px; }}
  pre.code {{ margin: 0; background: #F8F9FA; border: 1px solid #F1F3F4; padding: 10px; border-radius: 10px; font-size: 11px;
              overflow: auto; max-height: 180px; }}
</style>
</head>
<body>
<header>
  <h1>
    <span>{html.escape(title)}</span>
    <span class="badge">mode: {html.escape(mode)}</span>
    <span class="badge">rev {rev}</span>
    {craft_badge}
  </h1>
  <div class="toolbar">
    <span id="dgLiveTag" class="badge">静态台面</span>
    <button type="button" class="live-only" style="display:none" onclick="dgAct({{op:'tune'}})">一键调优</button>
    <button type="button" class="live-only" style="display:none" onclick="dgAct({{op:'set_canvas',direction:META.direction==='LR'?'TB':'LR'}})">切换 LR/TB</button>
    <button type="button" class="live-only" style="display:none" onclick="dgAct({{op:'auto_legend'}})">自动图例</button>
    <button onclick="zoom(0.85)">缩小 -</button>
    <button onclick="zoom(1, true)">100%</button>
    <button onclick="zoom(1.18)">放大 +</button>
    <button onclick="downloadSvg()">导出 SVG</button>
  </div>
</header>
<main>
  <section class="stage">
    <div class="viewport">
      <div id="svg-wrap">{svg_text}</div>
    </div>
    <div class="inspector-bar" id="inspect-out">提示：点击画布中的任意节点或连线，可查看其 ID 与语义信息。</div>
  </section>
  <aside>
    <div class="card">
      <h3>画布与版面账</h3>
      <div class="meta-row"><span>方向 / 声明宽</span><b>{html.escape(direction)} / {width_mm:g} mm</b></div>
      {fit_html}
      <div class="meta-row"><span>检查点</span><b>{html.escape(', '.join(checkpoints) or '无')}</b></div>
    </div>
    <div class="card">
      <h3>工艺审计 (6 规则) {craft_badge}</h3>
      {"".join(craft_rows) or "<div class='detail'>暂无工艺审计项</div>"}
    </div>
    {sugg_html}
    <div class="card">
      <h3>质量门 ({html.escape(str((gate_rep or {}).get('tier') or 'none'))})</h3>
      {"".join(gate_rows) or "<div class='detail'>暂无门数据</div>"}
    </div>
    <div class="card">
      <h3>图元与边清单</h3>
      <input id="invFilt" type="search" placeholder="筛选节点/边 ID…" style="width:100%;padding:4px 7px;margin-bottom:6px;border:1px solid var(--line);border-radius:5px;font-size:11.5px;"/>
      <div id="invBox">{inv_html}</div>
    </div>
  </aside>
</main>
<script>
const META = {state_json};
let scale = 1.0, DG_LIVE = false;
function zoom(factor, reset) {{
  scale = reset ? 1.0 : Math.max(0.4, Math.min(3.0, scale * factor));
  document.getElementById('svg-wrap').style.transform = 'scale(' + scale.toFixed(2) + ')';
}}
function downloadSvg() {{
  const svg = document.querySelector('#svg-wrap svg');
  if (!svg) return;
  const blob = new Blob([svg.outerHTML], {{type: 'image/svg+xml;charset=utf-8'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = (META.title || 'mechanism') + '.svg';
  a.click();
}}
async function dgAct(payload) {{
  if (!DG_LIVE) return;
  const out = document.getElementById('inspect-out');
  try {{
    const r = await fetch('/act', {{method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify(payload)}});
    const d = await r.json();
    if (d.ok) {{
      await fetch('/render', {{method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: '{{}}'}});
      location.reload();
    }} else if (out) {{
      out.textContent = '执行失败：' + (d.error || '');
    }}
  }} catch (ex) {{
    if (out) out.textContent = '服务请求异常：' + ex.message;
  }}
}}
function focusSvgToken(tok) {{
  const out = document.getElementById('inspect-out');
  let hit = 0;
  document.querySelectorAll('#svg-wrap [class="mark"], #svg-wrap [class="arrow"]').forEach(el => {{
    const t = (el.querySelector('title') || {{textContent: ''}}).textContent || '';
    const ok = tok && t.includes(tok);
    el.style.outline = ok ? '2px solid #2E5A63' : '';
    el.style.opacity = (!tok || ok) ? '1' : '0.45';
    if (ok) hit++;
  }});
  if (out && tok) out.textContent = hit ? ('已高亮匹配：' + tok + '（' + hit + ' 处）') : ('清单选中：' + tok);
}}
document.querySelectorAll('#svg-wrap [class="mark"], #svg-wrap [class="arrow"]').forEach(el => {{
  el.style.cursor = 'pointer';
  el.addEventListener('click', () => {{
    const t = el.querySelector('title');
    document.getElementById('inspect-out').textContent = t ? ('选中图元：' + t.textContent) : '已选中图形元素';
  }});
}});
document.querySelectorAll('#invBox .inv-row code').forEach(c => {{
  c.style.cursor = 'pointer';
  c.addEventListener('click', () => focusSvgToken(c.textContent.trim()));
}});
const invFilt = document.getElementById('invFilt');
if (invFilt) invFilt.addEventListener('input', () => {{
  const q = invFilt.value.trim().toLowerCase();
  document.querySelectorAll('#invBox .inv-row').forEach(r => {{
    r.style.display = (!q || r.textContent.toLowerCase().includes(q)) ? '' : 'none';
  }});
}});
if (location.protocol.startsWith('http')) {{
  fetch('/health').then(r => r.json()).then(d => {{
    if (d && (d.tool === 'aidiagram' || d.ok)) {{
      DG_LIVE = true;
      const tag = document.getElementById('dgLiveTag');
      if (tag) {{ tag.textContent = '实时服务'; tag.classList.add('good'); }}
      document.querySelectorAll('.live-only').forEach(b => b.style.display = '');
    }}
  }}).catch(() => {{}});
}}
</script>
</body>
</html>
"""
    hp.parent.mkdir(parents=True, exist_ok=True)
    hp.write_text(doc_html, encoding="utf-8", newline="\n")
    back = hp.read_text(encoding="utf-8")
    return {
        "ok": back == doc_html and "<svg" in back,
        "html": str(hp),
        "bytes": hp.stat().st_size,
        "readback_equal": back == doc_html,
    }

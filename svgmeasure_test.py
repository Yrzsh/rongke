# -*- coding: utf-8 -*-
"""第二层浏览器真尺子（`svgmeasure`）的正负控。

为什么必须单独立一份、而且必须真起浏览器：
  第一层 `svgq_test.py` 全绿**证明不了第二层能跑**。第二层的失败形态是
  「`ok=True` 但量出来的东西是错的」—— 静态检查与估算级测试都看不见。
  本仓已经栽过一次同型的跟头：像素法探针负控失败被删（见《改命》那条）。

承重断言是 **B5**：本机 font 目录里确实装着的字体，探针必须判「在」。
  这条不是装饰。第一版探针拿「一个故意不存在的字体名」当唯一基线，而那个
  名字在中文 Windows 上回退到的正是**微软雅黑本身** —— 于是 `msyh.ttc`
  明明在，宽度却与基线一模一样（1342.626953125 == 1342.626953125），判成
  「不在本机」。若一台机器只装了默认那一个中文字体，这个假阴性会直接翻成
  `missing_fonts` ⇒ **假 FAIL**。改成三条通用族基线（monospace/sans-serif/
  serif）后，六个字体逐个判对。B5 就是钉住这次修正的。

缺件纪律（沿用 `kb_convert_test.py`，本仓 I 型）：
  没装 playwright / 浏览器起不来 ⇒ **响亮 SKIP 且 rc=2**，绝不把「没跑」
  报成「通过」。唯一例外是 B5 的字体 oracle：它依赖本机装了什么字体，
  认不出来时单条 `[SKIP]` 写明原因，其余判据照跑照报。
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import time
from pathlib import Path

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import svgmeasure as sm                             # noqa: E402
from rongke import svgplot, svgq                                # noqa: E402

PASS: list[str] = []
FAIL: list[str] = []
SKIP: list[str] = []


def ck(cond: bool, label: str, extra: str = "") -> None:
    if cond:
        PASS.append(label)
        print(f"[PASS] {label}")
    else:
        FAIL.append(label)
        print(f"[FAIL] {label} {extra}")


def sk(label: str, why: str) -> None:
    SKIP.append(label)
    print(f"[SKIP] {label} —— {why}")


ROWS = [
    {"批次": f"第{i}批", "组别": "对照组" if i % 2 else "处理组",
     "转化率": 20 + i * 3 + (7 if i % 2 else 0),
     "温度": 25 + i * 1.5, "产量": 100 + i * 7}
    for i in range(1, 9)
]
BASE = {"x": "批次", "y": "转化率", "group": "组别",
        "width_mm": 89.0, "height_mm": 62.0, "title": "温度对转化率的影响"}

#: 本机字体目录 → 字体族名。**只用来给 B5 当 oracle**，不参与被测逻辑。
#: 认不出来就单条 SKIP，不猜、不拿被测代码自己的输出当预期值。
_FONT_ORACLE = [
    (Path("C:/Windows/Fonts"), {"msyh.ttc": "Microsoft YaHei",
                                "msyhbd.ttc": "Microsoft YaHei",
                                "simhei.ttf": "SimHei",
                                "simsun.ttc": "SimSun",
                                "arial.ttf": "Arial",
                                "Deng.ttf": "DengXian"}),
    (Path("/System/Library/Fonts"), {"Helvetica.ttc": "Helvetica",
                                     "ArialHB.ttc": "Arial"}),
    (Path("/usr/share/fonts"), {}),
]


def font_oracle() -> tuple[list[str], list[str]]:
    """本机字体 oracle，**两个方向都给**：(该判在的, 该判不在的)。

    判据来自**文件在不在**，与浏览器无关 —— 这样才有资格当预期值。
    只收文件名→族名映射确定的那些；映射不确定的（Noto / 文泉驿）不猜。
    ★ 按**族**聚合再判：一个族可能由多个文件提供（msyh.ttc / msyhbd.ttc），
      只要有一个在就算装了。逐个文件判会把同一个族同时塞进两张名单。
    """
    for d, mapping in _FONT_ORACLE:
        if not d.is_dir() or not mapping:
            continue
        files: dict[str, list[bool]] = {}
        for fn, fam in mapping.items():
            if fam in svgplot.FONT_STACK:
                files.setdefault(fam, []).append((d / fn).is_file())
        if files:
            return ([f for f, hits in files.items() if any(hits)],
                    [f for f, hits in files.items() if not any(hits)])
    return [], []


def render(kind: str, dest: Path, **over) -> dict:
    plan = dict(BASE, kind=kind)
    plan.update(over)
    return svgplot.render_svg(ROWS, plan, dest)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="rk_svgmeasure_"))

    # ══ A 段：不起浏览器也必须成立的部分 ══════════════════════════
    print("── A 缺件与边界（纯标准库，任何机器都跑）──")
    av, why = sm.available()
    ck(isinstance(av, bool) and isinstance(why, str) and (av or why),
       "A1 available() 给出布尔与理由；判 False 时理由非空（不许静默）",
       f"实得 {av!r} / {why!r}")

    r = sm.measure(tmp / "不存在.svg")
    ck(r["ok"] is False and "不存在.svg" in r["error"] and not r["boxes"],
       "A2 文件不存在 ⇒ ok=False 且点名路径，不抛异常也不返回空壳假通过",
       str(r)[:160])

    junk = tmp / "junk.svg"
    junk.write_text("<svg><text 这不是合法 XML", encoding="utf-8")
    try:
        rj = sm.measure(junk)
        raised = ""
    except Exception as e:                                   # noqa: BLE001
        rj, raised = {}, f"{type(e).__name__}: {e}"
    ck(not raised and isinstance(rj.get("ok"), bool),
       "A3 非法 XML ⇒ 不抛异常（浏览器会容错解析，ok 真假都行但必须是布尔）",
       raised or str(rj)[:160])

    # ══ B 段：真浏览器 ══════════════════════════════════════════
    print("\n── B 真尺子（要 playwright + Chromium）──")
    if not av:
        print(f"\n[SKIP] 整个 B 段 —— {why}")
        print("       第二层没跑就是没跑，**不等于通过**（本仓 I 型）。")
        print(f"\n[DONE] svgmeasure：{len(PASS)} PASS / {len(FAIL)} FAIL"
              f" / B 段未跑（缺可选依赖）")
        return 2 if not FAIL else 1

    t0 = time.time()
    sc = render("scatter", tmp / "scatter.svg", x="温度")
    rep = sm.measure(sc["svg"])
    print(f"  info: 首次量一张散点图 {time.time() - t0:.2f}s · {rep['engine']}")
    if not rep["ok"]:
        print(f"\n[SKIP] 整个 B 段 —— 浏览器起不来：{rep['error']}")
        print(f"\n[DONE] svgmeasure：{len(PASS)} PASS / {len(FAIL)} FAIL"
              f" / B 段未跑（浏览器不可用）")
        return 2 if not FAIL else 1

    lay = json.loads(Path(sc["layout"]).read_text(encoding="utf-8"))
    ids_doc = {t["id"] for t in lay["texts"]}
    ids_rep = {b["id"] for b in rep["boxes"]}
    ck(rep["ok"] is True and "chromium" in rep["engine"]
       and rep["n_boxes"] == lay["n_text"] == len(ids_rep)
       and ids_rep == ids_doc and not rep["texts_unchecked"],
       "B1 真出图真量：每段 <text> 都有一个框，id 与几何清单逐个对上",
       f"n_boxes={rep['n_boxes']} n_text={lay['n_text']} "
       f"unchecked={rep['texts_unchecked']}")

    ck(all(b["width"] > 0 and b["height"] > 0 and b.get("advance")
           for b in rep["boxes"]),
       "B2 每个框都有正宽高与前进宽度（零尺寸会被记 unchecked，不该混进来）")

    # B3 旋转：getBBox 不含自身 transform，必须经 getCTM 变回 viewBox。
    #    y 轴标签是 rotate(-90) 的长串 —— 用对了矩阵就该是「高 > 宽」。
    rot = [t for t in lay["texts"] if t.get("rotate")]
    if rot:
        rid = rot[0]["id"]
        b = next((x for x in rep["boxes"] if x["id"] == rid), None)
        ck(b is not None and b["height"] > b["width"],
           "B3 rotate(-90) 的 y 轴标签实测框高>宽（getCTM 真的用了，"
           "不是拿未变换的 getBBox 冒充）",
           str(b))
    else:
        sk("B3 旋转文字", "这份产物里没有带 rotate 的文本")

    # B4 负控：一个绝不存在的字体名必须判「不在」
    bogus = "__rk_no_such_font_9x7__"
    bsvg = tmp / "bogus.svg"
    bsvg.write_text(Path(sc["svg"]).read_text(encoding="utf-8")
                    .replace(svgplot.FONT_STACK, f"{bogus}, {svgplot.FONT_STACK}"),
                    encoding="utf-8")
    rb = sm.measure(bsvg)
    ck(rb["ok"] and bogus in rb["fonts_absent"] and bogus not in rb["fonts"],
       "B4 字体探针负控：绝不存在的字体名 ⇒ 判不在本机",
       f"present={rb['fonts']} absent={rb['fonts_absent']}")

    # B5 ★ 正控 + 反控：本机 font 目录说了算，两个方向都要判对。
    #    单基线法在正控这边失守（默认 sans-serif 就是雅黑，宽度与基线全等）。
    want_in, want_out = font_oracle()
    if not want_in and not want_out:
        sk("B5 字体探针双向 oracle",
           "本机字体目录给不出确定的文件名→族名映射，无法建立独立预期；"
           "不拿被测代码自己的输出当预期值")
    else:
        miss = [f for f in want_in if f not in rep["fonts"]]
        ck(not miss,
           f"B5 ★ 本机确实装着的 {want_in} 必须判在"
           "（单基线法会把系统默认那一个判成没装）",
           f"漏判={miss} present={rep['fonts']}")
        if want_out:
            wrong = [f for f in want_out if f not in rep["fonts_absent"]]
            ck(not wrong,
               f"B5b 本机确实没装的 {want_out} 必须判不在（正控不许变成"
               "「什么都判在」的永真门）",
               f"漏判={wrong} absent={rep['fonts_absent']}")
        else:
            sk("B5b 字体探针反控",
               "字体栈里映射确定的字体本机全装了，反控无从建立；"
               "合成负控见 B4")

    ck(rep["missing_fonts"] == [] and rep["fonts"],
       "B6 栈里有可用字体时 missing_fonts 为空（单个候选缺席是正常的回退链，"
       "不该翻成缺字回退）",
       f"fonts={rep['fonts']} missing={rep['missing_fonts']}")

    # B7 接进门：升级通路 + 措辞不许放大
    a = svgq.audit_svg(sc["svg"], layout=sc["layout"], measured=rep)
    gl = next(g for g in a["gates"] if g["name"] == "glyph_coverage")
    ck(a["tier"] == "measured" and gl["verdict"] == "PASS"
       and "不是逐字字形覆盖" in gl["detail"],
       "B7 实测喂进门 ⇒ tier=measured、字形门升 PASS，且 detail 照抄"
       "glyph_basis 不放大成逐字保证",
       f"tier={a['tier']} {gl['verdict']} {gl['detail'][:120]}")

    # B8 干净图型实测级不该有阻断
    for kind in ("scatter", "line", "hist"):
        rr = render(kind, tmp / f"{kind}.svg",
                    **({"x": "温度"} if kind == "scatter" else {}))
        mr = sm.measure(rr["svg"])
        aa = svgq.audit_svg(rr["svg"], layout=rr["layout"], measured=mr)
        ck(aa["tier"] == "measured" and not aa["blocking"],
           f"B8-{kind} 干净图型升到实测级后仍无阻断（实测不该凭空造红）",
           f"tier={aa['tier']} blocking={aa['blocking']}")

    # B9 实测级不许凭空造红，也不许把第一层的结论洗掉。
    #    barh / box 曾被第一层抓出真缺陷（两套类别轴重叠），渲染器已修；
    #    这里认「修好后两层都判干净」，并另用一份**人为造红**的产物证明
    #    第二层不是只会盖章 —— 造红手法与第一层同源，两层结论必须一致。
    for kind in ("barh", "box"):
        rr = render(kind, tmp / f"{kind}.svg")
        mr = sm.measure(rr["svg"])
        aa = svgq.audit_svg(rr["svg"], layout=rr["layout"], measured=mr)
        co = next(g for g in aa["gates"] if g["name"] == "collision")
        ck(mr["ok"] and aa["tier"] == "measured" and co["verdict"] == "PASS",
           f"B9-{kind} 渲染器修好后实测级判干净（第一层同判，两层不互相打脸）",
           f"tier={aa['tier']} {co['verdict']} {co['detail'][:100]}")

    # 造红：把一段文字挪到另一段头上，两层都必须判红。
    raw = Path(sc["svg"]).read_text(encoding="utf-8")
    lay = json.loads(Path(sc["layout"]).read_text(encoding="utf-8"))
    if len(lay["texts"]) >= 2:
        t0, t1 = lay["texts"][0], lay["texts"][1]
        import re as _re
        pat = _re.compile(r'(<text id="%s" x=")[0-9.\-]+(" y=")[0-9.\-]+(")'
                          % _re.escape(t1["id"]))
        red = tmp / "red.svg"
        red.write_text(pat.sub(lambda m: f'{m.group(1)}{t0["x"]:.1f}'
                               f'{m.group(2)}{t0["y"]:.1f}{m.group(3)}', raw),
                       encoding="utf-8")
        mr = sm.measure(red)
        aa = svgq.audit_svg(red, layout=sc["layout"], measured=mr)
        a1 = svgq.audit_svg(red, layout=sc["layout"])
        v2 = next(g for g in aa["gates"] if g["name"] == "collision")["verdict"]
        v1 = next(g for g in a1["gates"] if g["name"] == "collision")["verdict"]
        ck(mr["ok"] and v1 == v2 == "FIX BEFORE DELIVERY",
           "B9-red ★ 人为把两段文字叠在一起 ⇒ 估算级与实测级都判红"
           "（第二层不是只会盖章，两层结论一致）",
           f"估算={v1} 实测={v2}")

    # B10 死线：极小 timeout 必须如实失败，不抛不挂
    t1 = time.time()
    rt = sm.measure(sc["svg"], timeout=0.001)
    took = time.time() - t1
    ck(rt["ok"] is False and bool(rt["error"]) and took < 60,
       "B10 timeout 掐到 1ms ⇒ ok=False 写明原因，不抛异常也不挂住",
       f"ok={rt['ok']} took={took:.2f}s err={rt['error'][:100]}")

    # ══ C 段：跨解释器子进程那条路 ══════════════════════════════
    # 为什么必须验：荣珂可能跑在托管 3.13 上，而 playwright 只装在系统
    # Python312（与 matplotlib/PyMuPDF 同一种处境）。本机实测 3.13 宿主
    # → 子进程 Python312 → 量到 15 个框。这条路断了，安装版的第二层就是死的。
    print("\n── C 跨解释器子进程（安装版的真实处境）──")
    real_available = sm.available
    child_src = sm._CHILD
    ck("_measure_local" in child_src and "measure(" not in child_src,
       "C1 子进程入口只调 _measure_local，不调 measure()（后者会再找解释器、"
       "再起子进程 ⇒ 无限递归）",
       child_src)

    # 强制走子进程：把本进程的 available() 判成 False。子进程是新进程，
    # 不受这个替身影响，所以它照能量 —— 这正好隔离出「派发 + 管道」这一段。
    sm.available = lambda: (False, "测试替身：强制走子进程")
    try:
        rc_rep = sm.measure(sc["svg"])
        ck(rc_rep["ok"] is True and "子进程" in rc_rep["engine"]
           and rc_rep["n_boxes"] == rep["n_boxes"]
           and {b["id"] for b in rc_rep["boxes"]} == ids_rep,
           "C2 本进程没 playwright ⇒ 自动找装了的解释器走子进程，"
           "量到的框与本地逐个一致",
           f"ok={rc_rep['ok']} engine={rc_rep['engine']} "
           f"n={rc_rep['n_boxes']}/{rep['n_boxes']} err={rc_rep['error'][:160]}")

        sm._CHILD = "import sys\nsys.stderr.write('子进程故意失败\\n')\nsys.exit(3)\n"
        bad = sm.measure(sc["svg"])
        ck(bad["ok"] is False and "rc=3" in bad["error"] and not bad["boxes"],
           "C3 子进程非零退出 ⇒ ok=False 且 error 点名退出码，不抛不冒充",
           str(bad)[:200])

        sm._CHILD = "print('这不是 JSON')\n"
        junkrep = sm.measure(sc["svg"])
        ck(junkrep["ok"] is False and bool(junkrep["error"]),
           "C4 子进程输出解析不了 ⇒ ok=False 如实报，不返回空壳当通过",
           str(junkrep)[:200])
    finally:
        sm.available = real_available
        sm._CHILD = child_src

    print()
    if SKIP:
        print(f"⚠️ 有 {len(SKIP)} 条没量到（上面逐条写了原因）——"
              "没量到不等于通过，但也不假装成失败。")
    print(f"[DONE] svgmeasure 第二层真尺子：{len(PASS)} PASS / {len(FAIL)} FAIL"
          f" / {len(SKIP)} SKIP")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
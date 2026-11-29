# -*- coding: utf-8 -*-
"""实验台的 **HTTP 路由** 契约：`GET /api/lab`、`GET /api/lab/report`、`POST /api/lab`。

## 为什么单开这一套

`lab_test.py` 守的是台账层（record/matrix/gaps/timeline 的纯函数判据），
`ui_check.py` 只看 index.html 自己。而这三条路由是**网页与内核台账之间唯一的缝**：
  · GET 必须现算自 lab.py，不许另存一份；report 必须只读（预览不许落盘）；
  · POST 必须转 lab.record（同一处校验），写完读回的 verified 要原样端出去；
  · 任务运行中必须 409 挡写（内核可能正在写同一份 LAB.jsonl）。
把这些改成 200 空壳，lab_test 照样绿 —— 所以判据必须打在真 HTTP 上。

## 纪律（照 topic_route_test.py）

· **不碰真实 topics/**：RONGKE_DATA 指到临时目录，跑完核对真实台账指纹未变。
· **不启动内核**：屏蔽 Manager.boot。
· 每条判据带负控；另有一节**承重自检**：把 lab.record 换成空操作，
  「POST 真的落了盘」那条必须失守 —— 不失守 = 主断言读的是回包回声而不是磁盘。
"""
from __future__ import annotations

import hashlib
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


REAL_TOPICS = ROOT / "topics"
REAL_BEFORE = tree_fingerprint(REAL_TOPICS)

TMP = Path(tempfile.mkdtemp(prefix="_labroute_"))
os.environ["RONGKE_DATA"] = str(TMP)

import rongke.web.server as S                            # noqa: E402
import rongke.lab as L                                   # noqa: E402
from rongke import topic as T                            # noqa: E402

TR = T.topics_root()
if not str(TR).startswith(str(TMP)) or TR.resolve() == REAL_TOPICS.resolve():
    raise SystemExit(f"[FATAL] 临时台账根没生效（{TR}）—— 拒绝在真实台账上跑")

FAILED: list[str] = []


def check(label, got, want):
    good = got == want
    print(f"  [{'PASS' if good else 'FAIL'}] {label}")
    if not good:
        print(f"         期望 {want!r}，实际 {got!r}")
        FAILED.append(label)


def truthy(label, got):
    check(label, bool(got), True)


S.Manager.boot = lambda self: None                       # type: ignore[method-assign]
M = S.Manager()
httpd = S.Server(("127.0.0.1", 0), S.Handler)
httpd.mgr = M                                            # type: ignore[attr-defined]
PORT = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE = f"http://127.0.0.1:{PORT}"


def get(path):
    try:
        with OPENER.open(BASE + path, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def jget(path):
    st, body = get(path)
    try:
        return st, json.loads(body.decode("utf-8", "replace"))
    except Exception:                                    # noqa: BLE001
        return st, {}


def jpost(path, obj):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(obj).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with OPENER.open(req, timeout=15) as r:
            st, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        st, body = e.code, e.read()
    try:
        return st, json.loads(body.decode("utf-8", "replace"))
    except Exception:                                    # noqa: BLE001
        return st, {}


try:
    # ── 0. 对照 + 静态白名单 ──────────────────────────────
    print("\n── 0. 对照：未注册路由 / 实验台静态资产 ──")
    st, _ = get("/api/lab/definitely-not-a-route")
    check("未知 /api/ 路由 → 404", st, 404)
    for a in ("lab.js", "lab.css"):
        st, body = get("/static/" + a)
        check(f"静态白名单：{a} → 200", st, 200)
        truthy(f"{a} 非空", len(body) > 0)
    st, _ = get("/static/not-listed.js")
    check("★ 负控：没列出的资产 → 404", st, 404)

    # ── 1. 一个课题都没有 ⇒ 如实回空，引导建课题 ──────────
    print("\n── 1. 空数据根：no_topic 而不是 404 装坏 ──")
    st, d = jget("/api/lab")
    check("→ 200", st, 200)
    check("★ no_topic=True（界面据此显示建课题表单）", d.get("no_topic"), True)
    check("topics 为空清单", d.get("topics"), [])

    # ── 夹具：两个课题，当前 = lab-a ──────────────────────
    T.ensure_topic("lab-a", title="实验台探针 A", question="长得快不快？", root=TR)
    T.ensure_topic("lab-b", title="实验台探针 B", root=TR)
    T.set_current("lab-a", root=TR)
    LEDGER_BEFORE = tree_fingerprint(TR)

    # ── 2. GET 概览：现算自 lab.py，字段契约 ──────────────
    print("\n── 2. GET /api/lab 的字段契约（lab.js 逐字读这些键）──")
    st, d = jget("/api/lab")
    check("默认取当前课题 → 200", st, 200)
    check("slug = 当前课题", d.get("slug"), "lab-a")
    check("current 回显", d.get("current"), "lab-a")
    check("topics 列出两个", len(d.get("topics", [])), 2)
    for key in ("state", "matrix", "gaps", "actions", "digest", "timeline", "metrics"):
        truthy(f"★ 载荷含 {key}（前端视图的依据）", key in d)
    check("空台账 timeline 为空", d.get("timeline"), [])
    check("空台账 matrix 无行", d.get("matrix", {}).get("rows"), [])
    st, d = jget("/api/lab?slug=lab-b")
    check("显式 slug 切视图", d.get("slug"), "lab-b")
    st, d = jget("/api/lab?slug=no-such")
    check("★ 课题不存在 → 404（不是 200 空壳）", st, 404)
    st, d = jget("/api/lab?slug=../../config.json")
    check("★ slug 穿越 → 404", st, 404)

    # ── 3. POST 记录：转 lab.record，写完读回 ─────────────
    print("\n── 3. POST /api/lab 记录（与内核同一处校验）──")
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "strain", "code": "S01",
                               "species": "H. sinensis", "role": "candidate"})
    check("strain → 200", st, 200)
    check("ok=True", d.get("ok"), True)
    check("★ verified=True（写完读回，不是自称）", d.get("verified"), True)
    check("event.seq=1", d.get("event", {}).get("seq"), 1)
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "measure", "code": "S01",
                               "metric": "growth_rate", "value": 2.5, "n": 3})
    check("measure → 200", st, 200)
    check("measure verified", d.get("verified"), True)
    check("★ 单位由指标自动带出（mm/d）", d.get("event", {}).get("unit"), "mm/d")
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "observe", "code": "S02",
                               "growth": "slow", "temp_c": 23, "text": "长得慢"})
    check("observe → 200", st, 200)

    # 负控：校验与内核同源
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "measure", "code": "S01",
                               "metric": "growth_rate", "value": "慢"})
    check("★ 负控：定性字进定量字段 → 400", st, 400)
    truthy("拒绝理由是句人话", d.get("error"))
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "measure", "code": "S01",
                               "metric": "no-such-metric", "value": 1})
    check("★ 负控：未注册指标 → 400", st, 400)
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "bogus"})
    check("★ 负控：未知 kind → 400", st, 400)
    st, d = jpost("/api/lab", {"kind": "strain", "code": "X"})
    check("★ 负控：缺 slug → 400", st, 400)

    # GET 看到刚才记的（证明 POST 真落了盘，读的是磁盘）
    st, d = jget("/api/lab?slug=lab-a")
    tl = d.get("timeline", [])
    check("★ timeline 落了 3 条（POST 真写盘，GET 读得到）", len(tl), 3)
    check("state 定量 1 条", len(d.get("state", {}).get("measures", [])), 1)
    check("state 定性 1 条", len(d.get("state", {}).get("observes", [])), 1)
    codes = {r["code"] for r in d.get("matrix", {}).get("rows", [])}
    check("★ 矩阵含 S01/S02（observe 自动建株）", codes, {"S01", "S02"})
    truthy("★ 缺口现算（S02 只有定性 ⇒ 无测量缺口）",
           any(g["code"] == "S02" and g["kind"] == "missing" for g in d.get("gaps", [])))

    # ── 4. 作废：精确到 seq，必须写理由 ───────────────────
    print("\n── 4. POST 作废（retract）──")
    measure_seq = next(e["seq"] for e in tl if e["kind"] == "measure")
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "retract", "seq": measure_seq,
                               "reason": "脚本记重了"})
    check("retract → 200", st, 200)
    check("retract verified", d.get("verified"), True)
    st, d = jget("/api/lab?slug=lab-a")
    dead = [e for e in d.get("timeline", []) if e.get("retracted")]
    check("★ 被作废那条标 retracted=True", len(dead), 1)
    check("★ 作废理由带到视图", dead[0].get("retract_reason"), "脚本记重了")
    check("★ 作废后定量归零（折叠口径一致）", len(d.get("state", {}).get("measures", [])), 0)
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "retract", "seq": 1})
    check("★ 负控：作废不写理由 → 400", st, 400)
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "retract", "seq": 999,
                               "reason": "不存在"})
    check("★ 负控：作废不存在的 seq → 400", st, 400)

    # ── 5. report：只读预览，不许落盘 ─────────────────────
    print("\n── 5. GET /api/lab/report 只读 ──")
    fp_before = tree_fingerprint(TR)
    st, d = jget("/api/lab/report?slug=lab-a")
    check("report → 200", st, 200)
    truthy("md 含标题", "实验台账" in d.get("md", ""))
    truthy("csv 非空", len(d.get("csv", "")) > 0)
    check("★  report 预览不落盘（课题目录指纹未变）", tree_fingerprint(TR), fp_before)
    st, d = jget("/api/lab/report?slug=no-such")
    check("★ 课题不存在 → 404", st, 404)

    # ── 6. 运行中挡写（409）──────────────────────────────
    print("\n── 6. 任务运行中：POST 必须 409 ──")
    _orig_busy = M.busy
    M.busy = lambda: "任务正在运行"                       # type: ignore[method-assign]
    try:
        st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "strain", "code": "BUSY"})
        check("★ busy 时 POST → 409", st, 409)
        st, d = jget("/api/lab?slug=lab-a")
        check("★ 409 那条真没写进去（BUSY 不在盘上）",
              any(e.get("code") == "BUSY" for e in d.get("timeline", [])), False)
    finally:
        M.busy = _orig_busy                              # type: ignore[method-assign]

    # ── 7. 承重自检：把 record 换空操作，主断言必须失守 ────
    print("\n── 7. ★ 承重自检：POST 落盘判据读的是磁盘，不是回包回声 ──")
    _orig_record = L.record

    def _no_write(slug, kind, root=None, **fields):
        return {"ok": True, "verified": True, "kind": kind,
                "event": {"seq": 999, "kind": kind}, "file": "LAB.jsonl",
                "total_events": 1, "live_events": 1, "retracted": 0}

    L.record = _no_write                                 # type: ignore[assignment]
    try:
        st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "strain", "code": "GHOST"})
        check("空操作 record 仍回 200 ok（路由信了它）", (st, d.get("ok")), (200, True))
        st, d = jget("/api/lab?slug=lab-a")
        ghost = any(e.get("code") == "GHOST" for e in d.get("timeline", []))
        check("★ 换空操作后 GHOST 不在盘上 ⇒ 「POST 落盘」主断言失守（证明它承重）",
              ghost, False)
    finally:
        L.record = _orig_record                          # type: ignore[assignment]
    st, d = jpost("/api/lab", {"slug": "lab-a", "kind": "strain", "code": "REAL"})
    st, d = jget("/api/lab?slug=lab-a")
    check("★ record 已还原：真记录又落盘了（REAL 在）",
          any(e.get("code") == "REAL" for e in d.get("timeline", [])), True)

    # ── 8. GET 全程只读 ──────────────────────────────────
    print("\n── 8. GET 只读：所有 GET 之后台账未被它们改动 ──")
    fp_after_gets = tree_fingerprint(TR)
    jget("/api/lab?slug=lab-a")
    jget("/api/lab/report?slug=lab-a")
    jget("/api/lab?slug=lab-b")
    check("★ 连打三个 GET 后指纹未变", tree_fingerprint(TR), fp_after_gets)
finally:
    httpd.shutdown()
    httpd.server_close()

print("\n── 9. 真实 topics/ 未被本测试碰过 ──")
check("★ 真实 topics/ 指纹与开工前一致", tree_fingerprint(REAL_TOPICS), REAL_BEFORE)
shutil.rmtree(TMP, ignore_errors=True)

print("\n═══ 汇总 ═══")
if FAILED:
    print(f"  ✘ {len(FAILED)} 项失败")
    for x in FAILED:
        print(f"    - {x}")
    sys.exit(1)
print("  全部通过 ✔")
sys.exit(0)
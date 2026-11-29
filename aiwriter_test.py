# -*- coding: utf-8 -*-
"""把 `aiwriter/selftest.py` 挂进 regress.py 的薄包装。"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    runpy.run_module("aiwriter.selftest", run_name="__main__")

# Contributing to Rongke

Thank you for your interest in contributing to **Rongke (荣珂)**!  
感谢你关注并参与 **荣珂（Rongke）** 开源框架的建设！

---

## Licensing Scope / 许可边界说明

- Contributions to the repository source code (`rongke/`, `aideck/`, `aidiagram/`, `aitypeset/`, `aiwriter/`, tests, docs) are licensed under the **[Apache License 2.0](LICENSE)**.
- Do not modify `LICENSE-DESKTOP.txt` or introduce GPL/AGPL/NC dependencies into core runtime packages (`NOTICE.md` documents the clean separation).

---

## Development Setup & Checks / 开发环境与本地自检

1. Requires **Python 3.10+**. The core framework has zero third-party runtime dependencies (`dependencies = []` in `pyproject.toml`).
2. Before pushing changes, make sure Git keeps LF line endings (`eol_test.py` checks this strictly):

```bash
git config --local core.autocrlf false
python ci_local.py --quick
```

3. For full regression testing when your local environment has optional extras installed:

```bash
python regress.py
```

---

## Key Conventions / 重要工程约定

- **Single version source**: `rongke/__init__.py` (`__version__`) is the single source of truth; keep `CHANGELOG.md` aligned (`packaging_test.py` and `changelog_test.py` enforce this).
- **Line endings (LF)**: `.py`, `.md`, and `.html` files must use LF (`\n`), verified by `python eol_test.py`.
- **No hardcoded home paths**: Never hardcode user-specific home paths inside `rongke/` (`packaging_test.py` checks this).
- **No false completion**: Never weaken `gate.py` or `ci_local.py` assertions or substitute placeholder URLs in `pyproject.toml`.

---

## Pull Request Process / 提交 PR 流程

1. Open an issue before major kernel changes; documentation fixes and self-contained bugfixes can be submitted directly via PR.
2. Ensure `python ci_local.py --quick` passes with exit code `0`.
3. Never commit personal API keys, `runs/`, `memory/`, `topics/`, or signing keys.

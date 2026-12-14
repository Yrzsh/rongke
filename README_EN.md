[中文](README.md) | **English**

# Rongke (荣珂)

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Desktop License: Proprietary](https://img.shields.io/badge/Desktop_Binary-Proprietary-lightgrey.svg)](LICENSE-DESKTOP.txt)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Release](https://img.shields.io/badge/release-0.2.1-blue)](https://github.com/Yrzsh/rongke/releases/tag/0.2.1)

> A self-developed scientific research agent framework in Python 3.10+. Model orchestration, the execution loop, and completion gates live in this repository with zero third-party runtime dependencies — without wrapping external agent runtimes such as DSH, Claude Code, or Codex — while optionally integrating local [Paper Workbench](https://github.com/Yrzsh/paper-workbench) tools in-process.

| | Typical Agent Wrappers | Rongke |
|---|---|---|
| **Kernel** | External runtime with plugin hooks | Self-contained Python kernel (`rongke/`) |
| **Domain Tools** | Built from scratch | Reuses local `paper-workbench` tools, gates, and ledgers |
| **Completion Check** | Trusts model self-report | 9 programmatic completion gates (no self-certification) |

---

## Dual Licensing: Open-Source Framework, Proprietary Desktop App

| Artifact | License | File |
|---|---|---|
| Python framework source, `rongke-*.whl`, `rongke-*.tar.gz` | **Apache-2.0** (commercial use, modification, redistribution allowed) | [LICENSE](LICENSE) |
| Pre-built Windows desktop binaries (`RongkeSetup-*.exe`, `Rongke.exe`, trial/activation) | **Proprietary — All Rights Reserved** | [LICENSE-DESKTOP.txt](LICENSE-DESKTOP.txt) |

Third-party components, non-redistributed assets, and trademark boundaries are documented in [NOTICE.md](NOTICE.md).

---

## Bring Your Own Key (BYOK) & Desktop Trial Boundaries

| | Open-Source Framework | Desktop Software |
|---|---|---|
| **Price** | **Free forever** (Apache-2.0) | 30-day full trial, then term-licensed |
| **Model APIs** | **BYOK** (user provides own API key) | **BYOK** (user provides own API key) |
| **Activation** | None required | Offline Ed25519 machine-bound license key (`RK-M-...`) |

Upfront limitations (documented transparently in `README.md`):
1. **No payment gateway integrated** (`tools/order_new.py` only logs local ledger entries; payment confirmation requires signed callbacks).
2. **No auto-renewing subscriptions** (offline activation codes cannot be remotely revoked; renewals are manual).
3. **Term starts on order/delivery date** (offline codes do not track first-launch time).

---

## Installation (Python 3.10+)

### Python Framework / Wheel (Zero Core Dependencies)

```bash
pip install .
rongke --setup            # Inspect environment, missing optional tools, and presets
```

Copy `config.example.json` to `~/.rongke/config.json` to configure your local interpreter and optional MCP paths. Keep API keys in environment variables or `~/.rongke/secrets.json` (never commit keys to config files).

Optional extras (core agent loop, Web UI, and stdlib SVG plotting work without them):

```bash
pip install "rongke[figure]"    # matplotlib / pandas / openpyxl / PyMuPDF for publication figures
pip install "rongke[pdf]"       # PyMuPDF PDF extraction
pip install "rongke[com]"       # Windows COM automation (Origin)
pip install "rongke[desktop]"   # Embedded pywebview desktop window
```

### Built-In Zero-Dependency SVG Preview (`rongke/svgplot.py`)

Rongke includes a pure-stdlib SVG renderer (`plot_svg`) supporting 9 chart types (`line`, `time_series`, `scatter`, `bar`, `barh`, `hist`, `box`, `heatmap`, `matrix`) with CJK font fallbacks and 14 structural self-checks parsed back via `xml.etree`. Note: `plot_svg` produces **preview-grade** SVGs; publication-grade figures run through `plot_data` + `audit_figure` using `rongke[figure]`.

### Windows Desktop Installer

Pre-built `RongkeSetup-<version>.exe` installers are published on [Releases](https://github.com/Yrzsh/rongke/releases) under `LICENSE-DESKTOP.txt`.

---

## Quick Start

```bash
export COMMANDCODE_API_KEY="sk-..."      # or setx on Windows

python -m rongke --tools                 # List registered tools
python -m rongke --mcp                   # Check MCP server status
python -m rongke "Verify references: search 3 papers and fetch_doi for 2"
python -m rongke --json "..." > result.json
python -m rongke --web --port 8765       # Local Web console (stdlib http.server + SSE)
python -m rongke.app                     # Desktop window (WebView2 or Edge --app fallback)
```

---

## Kernel & Nine Programmatic Completion Gates

Key modules inside `rongke/`:
- `contract.py`: Goal contracts (deliverables, acceptance criteria, constraints, prohibitions)
- `loop.py`: `Plan -> Act -> Observe -> Verify` execution loop with convergence & stall detection
- `gate.py`: Nine programmatic completion gates checked before any task can finish
- `writing.py` / `stages.py` / `pitfalls.py`: Pure-stdlib writing lint, stage routing, and 30 built-in workflow guardrails
- `figure.py` / `svgplot.py` / `diagram_craft.py`: Multi-stage figure contracts, geometry checks, and post-render audits
- `tools.py` / `hooks.py` / `mcp_client.py` / `llm.py` / `citation.py` / `context.py`: Tool registry, workspace fence hooks, zero-dependency stdio JSON-RPC MCP client, OpenAI-compatible LLM client, DOI verification, and deterministic context compaction
- `aiwriter/` · `aidiagram/` · `aitypeset/` · `aideck/`: Specialized surfaces introduced in `0.2.1`

Before declaring completion, `gate.py` programmatically verifies all 9 gates:
1. Non-empty evidence
2. Cited `call_seq` exists in ledger
3. Cited tool call succeeded (`ok=True`)
4. Every acceptance criterion is backed by evidence
5. Deliverables are addressed (soft warning check)
6. Stage skills loaded
7. Writing lint check passed
8. Figure audit report fresh and passed
9. Group-meeting deck audit report fresh and passed

---

## Testing & Verification

```bash
# Fast local CI checks (EOL, workspace fence, packaging metadata, paths, changelog, billing, license gates)
python ci_local.py --quick

# Full local regression suite
python regress.py
```

---

## Community, Security & Legal

- [Changelog](CHANGELOG.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Code of Conduct](CODE_OF_CONDUCT.md)
- [Security Policy](SECURITY.md)
- [Notice & Third-Party Disclosures](NOTICE.md)
- Framework License: [Apache-2.0](LICENSE) · Desktop Binary Terms: [LICENSE-DESKTOP.txt](LICENSE-DESKTOP.txt)

# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| `0.2.x` | Yes |
| `< 0.2` | No |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub Issues.

Report security issues privately via GitHub Security Advisories:
https://github.com/Yrzsh/rongke/security/advisories/new

We aim to acknowledge reports within **72 hours** and coordinate remediation before public disclosure.

## Security Model & Boundaries

- **BYOK & secret storage**: Model API keys should be stored in environment variables or `~/.rongke/secrets.json` — never commit real keys or `issuing_key.txt` / `*.sk` private keys to the repository (enforced by `packaging_test.py` and `.gitignore`).
- **Workspace fences (`rongke/hooks.py`)**: File mutations pass through workspace fence checks and tool call ledgers.
- **Local Web Console (`rongke --web`)**: Binds locally for single-user workflows and includes zero external CDNs or remote font fetches.
- **Desktop activation**: Offline Ed25519 signature verification runs locally without phone-home telemetry.

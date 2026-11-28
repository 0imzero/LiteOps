# Contributing to LiteOps

Contributions, bug reports, and small focused pull requests are welcome.

## Design Constraints

Before adding a feature, please keep LiteOps's core constraints in mind:

1. **Zero runtime dependencies**: Backend code in `liteops/` must use only the Python 3.10+ standard library. Frontend code in `liteops/static/` must stay plain HTML/CSS/JS with no build toolchain and no external CDN assets.
2. **Low memory budget**: Keep steady-state RSS around ~25–35 MB and avoid spawning unnecessary subprocesses inside polling loops.
3. **Strict privilege boundary**: Any new privileged action must be a fixed subcommand in `liteops/helper.py` validated against `/etc/liteops/config.json`—never pass arbitrary shell strings from HTTP requests.
4. **Optionality**: Domain-specific integrations should be gated behind `config.json` `modules` flags so core Linux VPS users aren't affected.

## Local Development

```bash
# Run local preview server with synthetic demo data (password: demo)
python3 -m liteops.server --demo

# Run tests
python3 -m unittest discover -s tests -v

# Syntax-check frontend JS (requires Node.js)
node --check liteops/static/app.js
node --check liteops/static/charts.js
node --check liteops/static/term.js
node --check liteops/static/qr.js

# Run privacy & secret scanner before opening a PR
python3 scripts/privacy_check.py
```

## Pull Request Checklist

- [ ] Unit tests pass (`python3 -m unittest discover -s tests -v`)
- [ ] Privacy check passes (`python3 scripts/privacy_check.py`)
- [ ] No hardcoded IPs, domains, tokens, or personal hostnames
- [ ] Updated `CHANGELOG.md` under `[Unreleased]` if user-facing behavior changed

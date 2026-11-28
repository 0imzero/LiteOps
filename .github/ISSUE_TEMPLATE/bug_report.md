---
name: Bug report
about: Report a bug or unexpected behavior in LiteOps
title: "[Bug]: "
labels: bug
---

## Environment
- LiteOps version (`cat /opt/liteops/VERSION`):
- OS & kernel (`uname -a`, `/etc/os-release`):
- Python version (`python3 --version`):
- Reverse proxy (Nginx / Caddy / other):
- Enabled modules (`xui`, `clash_editor`, `warp`, `web_ssh`):

## What happened?
Describe the bug clearly.

## Steps to reproduce
1.
2.
3.

## Relevant logs (please redact any private IPs, domains, or tokens!)
```text
journalctl -u liteops -n 40 --no-pager
```

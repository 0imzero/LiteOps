"""LiteOps - Ultra-lightweight VPS & Proxy Ops Console."""
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VER_FILE = os.path.join(_ROOT, "VERSION")
try:
    with open(_VER_FILE, "r", encoding="utf-8") as _f:
        __version__ = _f.read().strip()
except OSError:
    __version__ = "1.0.0"

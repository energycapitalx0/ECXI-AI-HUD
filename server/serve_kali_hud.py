#!/usr/bin/env python3
"""serve_kali_hud.py — backwards-compatible shim for the UI-lane runner.

Kept so earlier run commands and receipts still work; the canonical runner is
`serve_ui_lanes.py`, which serves every wired lane (KALI + PENTAGI today).
"""
from __future__ import annotations

import serve_ui_lanes

if __name__ == "__main__":
    serve_ui_lanes.main()

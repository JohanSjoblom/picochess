#!/usr/bin/env python3
"""Run on the home server computer. Prints a short-lived single-use code, never the long-term key."""

import os
from pathlib import Path
from private_pairing import issue

base = Path(os.environ.get("PICO_IOS_DIST") or Path(__file__).resolve().parent.parent / "dist").resolve()
private = base.parent / "Private-MAME"
code = issue(private, (private / ".access-key").read_text().strip())
print(f"""
PicoChess - pair a private library

One-time code: {code[:4]} {code[4:]}

The code is valid for 10 minutes and can be used once. Open PicoChess from this
home server on your device, tap "Pair private library" and enter the code.
""")

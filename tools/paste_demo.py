"""Demo script: waits 5 seconds, then pastes a sample sentence into the focused window.

Usage:
    python tools/paste_demo.py [--method auto|clipboard|typing] [--shift-insert]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from hydra_voice.system.paste import PasteError, paste_text


def main() -> None:
    parser = argparse.ArgumentParser(description="Hydra Voice Stage 3 paste demo.")
    parser.add_argument("--method", default="auto", choices=["auto", "clipboard", "typing"])
    parser.add_argument("--shift-insert", action="store_true", help="Use Shift+Insert instead of Ctrl+V")
    parser.add_argument(
        "--text",
        default="Hello from Hydra Voice! नमस्ते, this is a clipboard-safe paste test.",
        help="Sample text to paste",
    )
    args = parser.parse_args()

    print("Focus your target window (Notepad, Chrome, VS Code, etc.)...")
    for sec in range(5, 0, -1):
        print(f"  Pasting in {sec}...")
        time.sleep(1.0)

    try:
        used = paste_text(
            args.text,
            paste_method=args.method,
            use_shift_insert=args.shift_insert,
        )
        print(f"Done! Method used: {used}")
    except PasteError as exc:
        print(f"Paste failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

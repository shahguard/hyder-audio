"""Stage 4 demo: floating no-focus button, fake level meter, and global hotkey logger.

Usage:
    python tools/button_demo.py [--hotkey F9] [--ptt]
"""

from __future__ import annotations

import argparse
import math
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from hydra_voice.system.hotkeys import HotkeyListener
from hydra_voice.system.single_instance import SingleInstanceError, SingleInstanceGuard
from hydra_voice.ui.button import FloatingButton, enable_dpi_awareness


def main() -> None:
    parser = argparse.ArgumentParser(description="Hydra Voice Stage 4 floating button demo.")
    parser.add_argument("--hotkey", default="F9", help="Global hotkey (default: F9)")
    parser.add_argument("--ptt", action="store_true", help="Enable push-to-talk mode")
    args = parser.parse_args()

    enable_dpi_awareness()
    try:
        guard = SingleInstanceGuard()
        if not guard.acquire():
            print("Another Hydra Voice instance is already running.", file=sys.stderr)
            sys.exit(1)
    except SingleInstanceError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

    root = tk.Tk()
    root.withdraw()

    state_lock = threading.Lock()
    sim_active = False

    def log(msg: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    button: FloatingButton

    def _run_fake_cycle() -> None:
        nonlocal sim_active
        log("State -> listening (simulated level meter for 2.5s)")
        button.post_state("listening")
        t0 = time.monotonic()
        while time.monotonic() - t0 < 2.5:
            with state_lock:
                if not sim_active:
                    break
            lvl = 0.25 + 0.7 * abs(math.sin((time.monotonic() - t0) * 6.0))
            button.post_level(lvl)
            time.sleep(0.05)

        log("State -> processing (1.0s)")
        button.post_state("processing")
        time.sleep(1.0)

        log("State -> error (1.5s, hover to see tooltip)")
        button.post_state("error", "Demo error tooltip: microphone test complete.")
        time.sleep(1.5)

        with state_lock:
            sim_active = False
        log("State -> idle")
        button.post_state("idle")

    def trigger_toggle() -> None:
        nonlocal sim_active
        with state_lock:
            if sim_active:
                sim_active = False
                log("Toggle -> stopping simulation")
                return
            sim_active = True
        threading.Thread(target=_run_fake_cycle, daemon=True).start()

    def ptt_start() -> None:
        nonlocal sim_active
        with state_lock:
            sim_active = True
        log("PTT -> START (listening)")
        button.post_state("listening")

        def _meter() -> None:
            t0 = time.monotonic()
            while True:
                with state_lock:
                    if not sim_active:
                        break
                button.post_level(0.3 + 0.65 * abs(math.sin((time.monotonic() - t0) * 8.0)))
                time.sleep(0.05)

        threading.Thread(target=_meter, daemon=True).start()

    def ptt_stop() -> None:
        nonlocal sim_active
        with state_lock:
            sim_active = False
        log("PTT -> STOP (processing -> idle)")
        button.post_state("processing")

        def _finish() -> None:
            time.sleep(0.8)
            button.post_state("idle")

        threading.Thread(target=_finish, daemon=True).start()

    button = FloatingButton(
        root,
        on_click=lambda: (log("Button clicked"), trigger_toggle()),
        on_position_change=lambda x, y: log(f"Button dragged to ({x}, {y})"),
    )

    listener = HotkeyListener(
        hotkey=args.hotkey,
        push_to_talk=args.ptt,
        on_toggle=lambda: (log(f"Hotkey {args.hotkey} toggle"), trigger_toggle()),
        on_ptt_start=ptt_start,
        on_ptt_stop=ptt_stop,
    )
    listener.start()
    log(
        f"Demo running (HWND=0x{button.hwnd:X}, hotkey={args.hotkey}, ptt={args.ptt}). "
        "Click the button or press the hotkey. Close console / Ctrl+C to exit."
    )

    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    finally:
        listener.stop()
        button.destroy()
        guard.release()


if __name__ == "__main__":
    main()

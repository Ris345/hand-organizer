"""Entry point.

Modes:
    (default)      overlay + mouse control
    --debug        + corner HUD
    --preview      M1 mode: OpenCV window only, no overlay, no mouse control
"""
from __future__ import annotations

import argparse
import sys
import threading

from .capture import CaptureThread
from .config import MODEL_PATH
from .tracker import HandResult, Tracker


def _preview_loop() -> None:
    """M1 mode: show the raw camera feed with 21 landmarks drawn on top."""
    import cv2

    from .gestures.pose import INDEX_MCP

    cap = CaptureThread()
    cap.open()
    cap.start()

    def on_result(res: HandResult) -> None:
        # Draw happens on main thread below using shared state.
        state["res"] = res

    tracker = Tracker(on_result)
    state: dict = {"res": None}

    print("preview: press q to quit")
    try:
        while True:
            got = cap.latest(timeout=1.0)
            if got is None:
                continue
            frame, ts_ms = got
            tracker.submit(frame, ts_ms)
            res: HandResult | None = state.get("res")
            if res and res.hand_present and res.landmarks is not None:
                h, w = frame.shape[:2]
                for i, lm in enumerate(res.landmarks):
                    x, y = int(lm.x * w), int(lm.y * h)
                    color = (0, 255, 0) if i == INDEX_MCP else (0, 200, 255)
                    cv2.circle(frame, (x, y), 4, color, -1)
                cv2.putText(frame, f"hand={res.handedness}", (10, 25),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
            cv2.imshow("hand-organizer preview", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cap.stop()
        tracker.close()
        cv2.destroyAllWindows()


def _full_run(debug: bool) -> None:
    from PySide6.QtCore import QCoreApplication, QTimer
    from PySide6.QtWidgets import QApplication

    from .controller import Controller
    from .hotkey import install_esc_hotkey
    from .input.macos_mouse import MouseAdapter
    from .keyboard.widget import KeyboardOverlay
    from .overlay.window import OverlayWindow

    import os
    import subprocess
    from .input.macos_mouse import request_accessibility

    if not request_accessibility(prompt=True):
        # Walk the parent chain up to the GUI app so the user can match it
        # against the Accessibility list in System Settings.
        def _parent(pid: int) -> tuple[int, str]:
            ppid = int(subprocess.check_output(
                ["ps", "-o", "ppid=", "-p", str(pid)], text=True).strip())
            comm = subprocess.check_output(
                ["ps", "-o", "comm=", "-p", str(ppid)], text=True).strip()
            return ppid, comm

        print("\nDiagnostic — this is the process lacking Accessibility, "
              "and its ancestor chain:", file=sys.stderr)
        print(f"  this process : {sys.executable}  (pid {os.getpid()})",
              file=sys.stderr)
        try:
            pid = os.getpid()
            depth = 0
            while depth < 8:
                pid, comm = _parent(pid)
                if pid <= 1:
                    break
                print(f"  ancestor     : {comm}  (pid {pid})", file=sys.stderr)
                low = comm.lower()
                if any(k in low for k in ("warp", "iterm", "terminal", "code",
                                          "cursor", "hyper", "alacritty",
                                          "kitty", "wezterm", "tabby", "ghost")):
                    print(f"\n  >>> GRANT ACCESSIBILITY TO: {comm} <<<",
                          file=sys.stderr)
                    break
                depth += 1
        except Exception as e:
            print(f"  (couldn't walk parent chain: {e})", file=sys.stderr)

        # Also open the Accessibility pane directly, in case macOS suppressed
        # the native prompt (it only auto-prompts once per process identity).
        try:
            subprocess.run(
                ["open",
                 "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"],
                check=False,
            )
        except Exception:
            pass
        print(
            "\n" + "━" * 72 + "\n"
            "  Accessibility permission is required.\n"
            "\n"
            "  macOS just opened a prompt (or you can open it manually):\n"
            "    System Settings → Privacy & Security → Accessibility\n"
            "\n"
            "  1. Find the app running this script (Terminal, iTerm, Warp,\n"
            "     VS Code, Cursor — whichever shell you launched `./run.sh` from).\n"
            "  2. Toggle it ON.\n"
            "  3. QUIT and RELAUNCH that terminal app — macOS caches the\n"
            "     permission at process start, so a running terminal won't\n"
            "     see the change until it is fully quit.\n"
            "  4. Re-run:  ./run.sh --debug\n"
            + "━" * 72,
            file=sys.stderr,
        )
        sys.exit(2)

    app = QApplication(sys.argv)
    screen = app.primaryScreen().geometry()
    overlay = OverlayWindow(debug_hud=debug)
    overlay.show()
    keyboard_overlay = KeyboardOverlay()
    # Starts hidden; controller shows it when keyboard mode engages.

    controller = Controller(
        screen_w=screen.width(), screen_h=screen.height(),
        overlay=overlay, debug=debug,
        keyboard_overlay=keyboard_overlay,
    )

    # Hotkey: Esc quits (and cleanly releases any held button via atexit chain).
    _monitor = install_esc_hotkey(lambda: QTimer.singleShot(0, QCoreApplication.quit))

    # Capture + tracker threads.
    cap = CaptureThread()
    cap.open()
    cap.start()

    tracker = Tracker(controller.on_hand_result)
    stop_flag = threading.Event()

    def pump():
        while not stop_flag.is_set():
            got = cap.latest(timeout=0.5)
            if got is None:
                continue
            frame, ts_ms = got
            try:
                tracker.submit(frame, ts_ms)
            except Exception as e:
                print(f"tracker.submit error: {e}", file=sys.stderr)

    pump_thread = threading.Thread(target=pump, daemon=True, name="TrackerPump")
    pump_thread.start()

    try:
        rc = app.exec()
    finally:
        stop_flag.set()
        cap.stop()
        tracker.close()
        controller.shutdown()
    sys.exit(rc)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true", help="M1 preview (OpenCV, no mouse control)")
    parser.add_argument("--debug", action="store_true", help="show HUD")
    args = parser.parse_args()

    if not MODEL_PATH.exists():
        print(f"ERROR: model missing at {MODEL_PATH}\nRun: python scripts/fetch_model.py", file=sys.stderr)
        sys.exit(2)

    if args.preview:
        _preview_loop()
    else:
        _full_run(debug=args.debug)


if __name__ == "__main__":
    main()

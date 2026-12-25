"""Webcam capture thread. Drop-oldest, never buffer stale frames."""
from __future__ import annotations

import queue
import threading
import time
from typing import Optional

import cv2

from .config import CFG


class CaptureThread(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="CaptureThread")
        self._cap: Optional[cv2.VideoCapture] = None
        self._q: queue.Queue = queue.Queue(maxsize=1)
        self._stop = threading.Event()

    def open(self) -> None:
        # First launch triggers macOS camera-permission dialog asynchronously.
        # Retry briefly so a slow "Allow" click doesn't crash the app.
        deadline = time.monotonic() + 10.0
        last_err = None
        while time.monotonic() < deadline:
            cap = cv2.VideoCapture(CFG.camera_index)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, CFG.capture_width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CFG.capture_height)
            cap.set(cv2.CAP_PROP_FPS, CFG.target_fps)
            if cap.isOpened():
                self._cap = cap
                return
            cap.release()
            last_err = "camera not ready"
            time.sleep(0.5)
        raise RuntimeError(
            f"could not open camera index {CFG.camera_index} after 10s. "
            "Grant Camera permission to your terminal in "
            "System Settings → Privacy & Security → Camera, then relaunch. "
            f"(last: {last_err})"
        )

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        assert self._cap is not None, "call open() first"
        while not self._stop.is_set():
            ok, frame = self._cap.read()
            if not ok:
                time.sleep(0.01)
                continue
            ts_ms = time.monotonic_ns() // 1_000_000
            # Drop-oldest: if consumer hasn't picked up, replace.
            try:
                self._q.put_nowait((frame, ts_ms))
            except queue.Full:
                try:
                    self._q.get_nowait()
                except queue.Empty:
                    pass
                self._q.put_nowait((frame, ts_ms))
        if self._cap is not None:
            self._cap.release()

    def latest(self, timeout: float = 0.5) -> Optional[tuple]:
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return None

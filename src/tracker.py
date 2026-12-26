"""MediaPipe Tasks HandLandmarker wrapper (LIVE_STREAM mode)."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Optional

import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision

from .config import CFG, MODEL_PATH


@dataclass
class HandResult:
    now_ms: float
    hand_present: bool
    handedness: Optional[str] = None
    landmarks: Optional[list] = None  # list of 21 normalized landmarks (with .x, .y, .z)
    # Per-hand landmarks keyed by handedness ("Left"/"Right"). When one hand
    # is visible, both `landmarks`/`handedness` (legacy) and `hands` are set.
    hands: Optional[dict] = None


ResultCallback = Callable[[HandResult], None]


class Tracker:
    def __init__(self, on_result: ResultCallback) -> None:
        self._on_result = on_result
        self._lock = threading.Lock()
        self._last_ts_ms = 0
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"model not found at {MODEL_PATH}. run: python scripts/fetch_model.py"
            )
        options = mp_vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(MODEL_PATH)),
            running_mode=mp_vision.RunningMode.LIVE_STREAM,
            num_hands=CFG.num_hands,
            result_callback=self._on_mp_result,
        )
        self._landmarker = mp_vision.HandLandmarker.create_from_options(options)

    def close(self) -> None:
        with self._lock:
            self._landmarker.close()

    def submit(self, bgr_frame, ts_ms: int) -> None:
        import cv2  # local import to keep module import light for tests

        rgb = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        with self._lock:
            # MediaPipe LIVE_STREAM demands strictly increasing timestamps.
            # Two frames in the same ms (fast M-series chips) tie otherwise.
            if ts_ms <= self._last_ts_ms:
                ts_ms = self._last_ts_ms + 1
            self._last_ts_ms = ts_ms
            self._landmarker.detect_async(mp_image, ts_ms)

    def _on_mp_result(self, result, output_image, timestamp_ms: int) -> None:
        hands = result.hand_landmarks or []
        handed = result.handedness or []
        if not hands:
            self._on_result(HandResult(now_ms=float(timestamp_ms), hand_present=False))
            return
        # Collect (label, landmarks) pairs preserving order.
        labeled: list[tuple[str | None, object]] = []
        for i, lms in enumerate(hands):
            label = None
            if i < len(handed) and handed[i]:
                label = handed[i][0].category_name
            labeled.append((label, lms))

        by_label: dict = {}
        if len(labeled) >= 2:
            # Two hands visible — ALWAYS expose one as Left and one as Right.
            # MediaPipe sometimes labels both the same side; in that case
            # split them by horizontal position (leftmost → Left after the
            # selfie mirror we apply downstream; here we pre-swap because
            # the controller does the x-flip).
            (l1, h1), (l2, h2) = labeled[0], labeled[1]
            # x0 = wrist x; use that as a rough hand position.
            x1, y1 = h1[0].x, h1[0].y
            x2, y2 = h2[0].x, h2[0].y
            # Guard against MediaPipe hallucinating two detections from one
            # real hand — their wrists are nearly identical. Treat as one.
            if ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5 < 0.08:
                label = labeled[0][0] or "Right"
                by_label[label] = h1
            else:
                # In unflipped camera coords: smaller x = left side of frame
                # = user's RIGHT hand after mirroring. Pre-swap so the final
                # map reads in physical-hand terms (Left/Right of the user).
                left_hand, right_hand = (h1, h2) if x1 > x2 else (h2, h1)
                by_label["Left"] = left_hand
                by_label["Right"] = right_hand
        else:
            for label, lms in labeled:
                if label is None:
                    continue
                if label not in by_label:
                    by_label[label] = lms

        legacy_label = next(iter(by_label), None)
        legacy_lms = by_label.get(legacy_label) if legacy_label else None
        self._on_result(HandResult(
            now_ms=float(timestamp_ms),
            hand_present=True,
            handedness=legacy_label,
            landmarks=legacy_lms,
            hands=by_label,
        ))

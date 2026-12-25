"""Central knobs. Keep all magic numbers here so tuning is one file to edit."""
from dataclasses import dataclass
from pathlib import Path


MODEL_PATH = Path.home() / ".cache" / "hand-organizer" / "hand_landmarker.task"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/latest/hand_landmarker.task"
)


@dataclass(frozen=True)
class Config:
    camera_index: int = 0
    capture_width: int = 640
    capture_height: int = 480
    target_fps: int = 30

    dead_zone_margin: float = 0.08
    pinch_down_ratio: float = 0.45
    pinch_up_ratio: float = 0.65

    open_palm_hold_ms: int = 350
    pinch_pending_window_ms: int = 180
    click_double_window_ms: int = 350
    drag_min_px: float = 8.0
    pinch_debounce_ms: int = 120
    post_pinch_pointer_freeze_ms: int = 80
    tracking_lost_ms: int = 150

    one_euro_min_cutoff: float = 1.5
    one_euro_beta: float = 0.30

    which_hand: str = "Right"

    # Two-hand tracking (keyboard mode needs both hands).
    num_hands: int = 2

    # Mode-switch gestures.
    keyboard_enter_palms_hold_ms: int = 400
    keyboard_exit_fist_hold_ms: int = 200

    # Keyboard modifiers.
    shift_double_tap_window_ms: int = 350


CFG = Config()

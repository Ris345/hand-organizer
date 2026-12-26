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

    # Space-switch dispatch.
    #   "hammerspoon" → shell out to `hs -c hs.spaces.*`. The only
    #                   method that actually works on macOS Sequoia
    #                   without a bound keyboard shortcut. DEFAULT.
    #                   One-time setup: `brew install --cask hammerspoon`
    #                   then launch Hammerspoon.app once.
    #   "gesture"     → synthesize CGEvent swipe. Gets filtered by
    #                   WindowServer on Sequoia (kept for older macOS).
    #   "hotkey"      → post a keyboard shortcut. Requires the shortcut
    #                   to be bound under Mission Control in Settings.
    #   "private"     → undocumented SkyLight data-switch; no animation
    #                   on Sequoia for non-system processes.
    space_switch_method: str = "hammerspoon"
    # The shortcut to post. Must match whatever's actually bound in
    # System Settings → Keyboard → Keyboard Shortcuts → Mission Control.
    # Ctrl+Left / Ctrl+Right is the macOS default, but Sequoia sometimes
    # hides those rows; if yours doesn't exist, bind a free combo there
    # (e.g. Ctrl+Option+Left/Right) and set the same string here.
    space_switch_hotkey_left: str = "ctrl+left"
    space_switch_hotkey_right: str = "ctrl+right"

    # Two-hand tracking (keyboard mode needs both hands).
    num_hands: int = 2

    # Mode-switch gestures.
    keyboard_enter_palms_hold_ms: int = 400
    keyboard_exit_fist_hold_ms: int = 200
    # Debounce for the "two hands → keyboard, else cursor" rule.
    # Entering is snappy; exiting tolerates a long dropout so a hand
    # momentarily leaving the frame doesn't boot you out mid-typing.
    # Cursor mode is the stable default. Keyboard mode requires a
    # deliberate sustained two-hand gesture to enter, and drops back
    # to cursor quickly if either hand disappears. This prevents
    # accidental 2nd-hand detections from breaking cursor+swipe use.
    mode_enter_debounce_ms: int = 800
    mode_exit_debounce_ms: int = 400
    # After any mode switch, swallow pinch events for this window so a
    # hand just returning to frame can't fire a click.
    mode_change_pinch_mute_ms: int = 350

    # Keyboard modifiers.
    shift_double_tap_window_ms: int = 350


CFG = Config()

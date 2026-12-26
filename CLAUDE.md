# CLAUDE.md

Guidance for AI coding agents working in this repo. Keep this file short — it's always loaded into context.

## What this project is

One-hand cursor control + two-hand virtual keyboard driven by a webcam, on macOS. MediaPipe HandLandmarker detects hands, PySide6 renders translucent click-through overlays, and Quartz CGEvent injects mouse/keyboard events into the focused app.

## Architecture (fast tour)

- `src/capture.py` — webcam capture thread (drop-oldest).
- `src/tracker.py` — MediaPipe HandLandmarker in LIVE_STREAM mode; emits `HandResult` with per-hand landmarks keyed `"Left"`/`"Right"` (deduplicated when MediaPipe collides labels).
- `src/gestures/` — pure logic, no OS/CV.
  - `pose.py` — open palm, fist, four-finger-together.
  - `pinch.py` — `PinchLatch` (hysteresis) + `DualPinch` (mutex index-thumb vs middle-thumb).
  - `fsm.py` — pinch FSM: click / double-click / drag / drag-cancel.
  - `swipe.py` — 4-finger horizontal sweep tracker with glitch filter + direction gate.
  - `mode.py` — two-hand presence toggles cursor ↔ keyboard mode.
- `src/keyboard/` — virtual keyboard: split-QWERTY `layout.py`, shift/caps/layer `state.py`, keyboard overlay `widget.py`.
- `src/input/` — macOS OS-call layer.
  - `macos_mouse.py` — CGEvent mouse (left-click / double-click / drag / Ctrl+Arrow).
  - `macos_keyboard.py` — CGEvent keystrokes using real US-QWERTY keycodes + Shift flag (so Google Docs / Chrome accept them).
  - `macos_hammerspoon.py` — shells out to `hs -c` for Space switching + raising our windows onto the current Space (only reliable path on macOS Sequoia).
  - `macos_hotkey.py`, `macos_gesture.py`, `macos_spaces.py` — alternative Space-switch backends, selected via `CFG.space_switch_method`.
- `src/overlay/window.py` + `src/keyboard/widget.py` — translucent click-through top-level widgets. Both set `CanJoinAllSpaces` + `NSScreenSaverWindowLevel` + reapply on a 200 ms poll.
- `src/controller.py` — glue layer. MediaPipe thread computes a `Snapshot`; Qt-thread `_drain` dispatches `Intent`s to the mouse/keyboard adapters and drives overlay visibility by mode.
- `src/main.py` — entry point.
- `run.sh` — one-shot host launcher: venv, deps, model fetch, Hammerspoon init, then `python -m src.main`.
- `tests/` — 49 unit tests, all pure-logic (no Qt/CV/OS imports). Run with `./run.sh test`.

## Modes

Mutually exclusive, driven by `ModeSwitch` in `gestures/mode.py`:
- **Cursor mode** (one or zero hands visible): pointer control with `which_hand` (default `Right`). Pinch thumb-to-index = click/drag/double-click via FSM. Pinch thumb-to-middle = immediate double-click (open folder).
- **Keyboard mode** (two hands visible): split QWERTY. Each hand's index knuckle (INDEX_MCP) controls its half via `cam_to_bar` mapping. Pinch = press. Shift supports one-shot and caps-lock (double-tap).

Mode-switch debounce is asymmetric: 150 ms to enter keyboard, **2 s** to exit so a one-frame hand loss while typing doesn't flip you back to cursor. 350 ms post-transition pinch mute kills phantom clicks.

## Space switching (hard-won context)

- macOS Sequoia filters synthetic trackpad gesture events from non-system processes. `CGEvent kCGEventTypeGesture` posts but does nothing visible.
- `com.apple.symbolichotkeys` plist writes land but `cfprefsd` + WindowServer cache state through login; no public reload trigger.
- `CanJoinAllSpaces` + `NSScreenSaverWindowLevel` on our Qt overlays is set but Sequoia frequently ignores it until the window is explicitly re-ordered.
- **Working path**: Hammerspoon (`hs.spaces.gotoSpace`) with the IPC CLI (`hs -c`). Requires `brew install --cask hammerspoon`, launch once, then `hs.ipc.cliInstall()` in its console. `run.sh` auto-writes `~/.hammerspoon/init.lua` with `require("hs.ipc")` on first launch.
- After a Space switch we also call `hs.application.applicationForPID(our_pid):allWindows():raise()` to pull the overlays onto the new Space via Hammerspoon's entitlements.

## Dev conventions

- Write new code for readability over cleverness. Pure logic in `gestures/` + `keyboard/*/state.py` + `keyboard/layout.py` is heavily unit-tested; keep the test-to-logic ratio high there.
- Qt / CV / OS modules intentionally have no tests — they're thin wrappers over external APIs.
- Prefer injecting into controllers rather than importing singletons — see how `_poster` in `macos_mouse.py` is swappable for tests.
- Config lives in `src/config.py` (single frozen dataclass). Don't scatter magic numbers.
- `./run.sh test` must stay green. 49 passing is the current bar.

## Known rough edges

- Hand-tracking accuracy degrades at frame edges and under strong backlight; this is upstream to MediaPipe.
- The four-finger swipe can over/under-fire depending on hand velocity. Tune `src/gestures/swipe.py` (`threshold`, `min_monotonic_frames`, `cooldown_ms`).
- Private SkyLight API (`src/input/macos_spaces.py`) still ships as a fallback (`CFG.space_switch_method = "private"`) but does NOT animate visually on Sequoia for non-system processes.

## Commit hygiene

Follow `~/.claude/rules/git-rules.md`:
- Conventional Commits (`feat:` / `fix:` / `chore:` / `refactor:` / `test:`).
- Stage explicit paths — no `git add .` or `-A`.
- Never commit secrets; `.gitignore` covers `.env*`, keys, models.
- Commit and push to `main` without asking when a unit of work is done.

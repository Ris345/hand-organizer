"""Space switching via Hammerspoon's CLI.

Hammerspoon is signed with entitlements that let it switch Spaces
reliably on Sequoia (where every public / undocumented in-process path
is now filtered by WindowServer). We shell out to `hs -c` with a
one-line Lua snippet.

Setup, one-time:
    brew install --cask hammerspoon
    # Launch Hammerspoon.app once so it registers.
    # Open its preferences, enable "Launch at login" (optional).
    # IPC is enabled by default; run `hs -c 'return 1'` to confirm.

If Hammerspoon isn't installed or the CLI returns non-zero, we fall
back to a no-op and print a one-line hint.
"""
from __future__ import annotations

import shutil
import subprocess


def available() -> bool:
    return shutil.which("hs") is not None


def raise_windows_of_pid(pid: int) -> bool:
    """[Legacy] Raise every window of the given PID via the Accessibility
    path. Doesn't see click-through overlays; prefer
    move_window_ids_to_current_space()."""
    if not available():
        return False
    lua = (
        f"local app = hs.application.applicationForPID({int(pid)}); "
        "if app == nil then return 'no-app' end; "
        "local wins = app:allWindows(); "
        "local n = 0; "
        "for _, w in ipairs(wins) do w:raise(); n = n + 1 end; "
        "return 'raised:' .. tostring(n)"
    )
    try:
        result = subprocess.run(
            ["hs", "-c", lua],
            capture_output=True, text=True, timeout=2.0,
        )
        out = (result.stdout or "").strip()
        if result.returncode != 0:
            return False
        return out.startswith("raised:")
    except Exception:
        return False


def switch_space_and_move_windows(direction: str,
                                   window_ids: list[int]) -> bool:
    """Atomic: compute neighbor Space, gotoSpace(target), verify, then
    moveWindowToSpace(target) for each window ID — all in one Lua call
    using the SAME target space ID. Avoids the race where a separate
    `move_ids` call queries `activeSpaceOnScreen` mid-animation and
    gets a transition Space.
    """
    if not available():
        return False
    if direction not in ("left", "right"):
        return False
    step = "1" if direction == "right" else "-1"
    ids_lua = "{" + ",".join(str(int(w)) for w in window_ids) + "}"
    lua = (
        "local sp = require('hs.spaces'); "
        "local scr = require('hs.screen').primaryScreen():getUUID(); "
        "local all = sp.spacesForScreen(scr); "
        "local n = #all; "
        "if n == 0 then return 'no-spaces' end; "
        "local cur = sp.activeSpaceOnScreen(scr); "
        "local idx = nil; "
        "for i, s in ipairs(all) do if s == cur then idx = i break end end; "
        "if idx == nil then return 'no-active' end; "
        f"local nxt = ((idx - 1 + ({step})) % n) + 1; "
        "local target = all[nxt]; "
        # Switch, verify, retry once if needed.
        "sp.gotoSpace(target); "
        "hs.timer.usleep(150000); "
        "local ok = sp.activeSpaceOnScreen(scr) == target; "
        "if not ok then sp.gotoSpace(target); hs.timer.usleep(150000); "
        "  ok = sp.activeSpaceOnScreen(scr) == target end; "
        # Move windows to the exact target ID, not whatever
        # activeSpaceOnScreen thinks right now.
        f"local ids = {ids_lua}; "
        "local moved = 0; "
        "for _, wid in ipairs(ids) do "
        "  local r = sp.moveWindowToSpace(wid, target); "
        "  if r then moved = moved + 1 end "
        "end; "
        "return 'switch:' .. tostring(idx) .. '->' .. tostring(nxt) "
        "  .. '/landed=' .. tostring(ok) "
        "  .. '/moved=' .. tostring(moved) .. '/' .. tostring(#ids)"
    )
    try:
        result = subprocess.run(
            ["hs", "-c", lua],
            capture_output=True, text=True, timeout=3.0,
        )
        out = (result.stdout or "").strip()
        if result.returncode != 0:
            print(f"[hammerspoon] combined exited {result.returncode}: "
                  f"{(result.stderr or '').strip()}", flush=True)
            return False
        # Tolerate the "Loading extension" prefix the first time `hs.timer`
        # or `hs.spaces` is required in a session.
        marker = out.find("switch:")
        if marker < 0:
            print(f"[hammerspoon] combined: skipped: {out!r}", flush=True)
            return False
        print(f"[hammerspoon] {direction}: {out[marker:]}", flush=True)
        return True
    except Exception as e:
        print(f"[hammerspoon] combined error: {e}", flush=True)
        return False


def move_window_ids_to_current_space(window_ids: list[int]) -> bool:
    """Move specific CGWindowIDs to whatever Space is currently focused.

    This is the right path for our overlays: they're click-through and
    non-focusable, so Accessibility doesn't expose them to
    `hs.application:allWindows()` — but `hs.spaces.moveWindowToSpace`
    takes a raw CGWindowID and WindowServer honors it regardless.
    """
    if not available() or not window_ids:
        return False
    ids_lua = "{" + ",".join(str(int(w)) for w in window_ids) + "}"
    # activeSpaceOnScreen returns the current USER Space (never a system
    # transition Space, which is what causes 'target space ID X does not
    # refer to a user space' errors mid-animation).
    lua = (
        "local sp = require('hs.spaces'); "
        "local scr = require('hs.screen').primaryScreen():getUUID(); "
        "local s = sp.activeSpaceOnScreen(scr); "
        "if s == nil then return 'no-space' end; "
        f"local ids = {ids_lua}; "
        "local ok, err = 0, nil; "
        "for _, wid in ipairs(ids) do "
        "  local r, e = sp.moveWindowToSpace(wid, s); "
        "  if r then ok = ok + 1 else err = tostring(e) end "
        "end; "
        "return 'moved:' .. tostring(ok) .. (err and ('/err=' .. err) or '')"
    )
    try:
        result = subprocess.run(
            ["hs", "-c", lua],
            capture_output=True, text=True, timeout=2.0,
        )
        out = (result.stdout or "").strip()
        if result.returncode != 0:
            print(f"[hammerspoon] move_ids exited {result.returncode}: "
                  f"{(result.stderr or '').strip()}", flush=True)
            return False
        print(f"[hammerspoon] move_ids({window_ids}): {out}", flush=True)
        # True only when every window moved successfully — lets the caller
        # skip a follow-up retry.
        return out == f"moved:{len(window_ids)}"
    except Exception as e:
        print(f"[hammerspoon] move_ids error: {e}", flush=True)
        return False


def switch_space(direction: str) -> bool:
    """direction: 'left' | 'right'. Returns True on success."""
    if not available():
        print("[hammerspoon] `hs` CLI not found. Install with: "
              "brew install --cask hammerspoon", flush=True)
        return False
    # `hs.spaces` doesn't ship with `nextSpace` / `previousSpace`; we have
    # to find the current Space in the per-screen list and pick a neighbor.
    # Wrap around at the ends so a user who's on the rightmost Space can
    # keep swiping right to loop to the first.
    step = "1" if direction == "right" else "-1"
    lua = (
        "local sp = require('hs.spaces'); "
        "local scr = require('hs.screen').primaryScreen():getUUID(); "
        "local all = sp.spacesForScreen(scr); "
        "local n = #all; "
        "if n == 0 then return 'no-spaces' end; "
        "local cur = sp.activeSpaceOnScreen(scr); "
        "local idx = nil; "
        "for i, s in ipairs(all) do if s == cur then idx = i break end end; "
        "if idx == nil then return 'no-active' end; "
        f"local nxt = ((idx - 1 + ({step})) % n) + 1; "
        "local target = all[nxt]; "
        "sp.gotoSpace(target); "
        # Verify the switch actually landed. Sequoia sometimes no-ops
        # gotoSpace silently; retry once if that happened.
        "hs.timer.usleep(150000); "
        "local verify = sp.activeSpaceOnScreen(scr); "
        "if verify ~= target then sp.gotoSpace(target); "
        "  hs.timer.usleep(150000); "
        "  verify = sp.activeSpaceOnScreen(scr); "
        "end; "
        "return 'ok:' .. tostring(idx) .. '->' .. tostring(nxt) "
        "  .. '/landed=' .. tostring(verify == target)"
    )
    try:
        result = subprocess.run(
            ["hs", "-c", lua],
            capture_output=True, text=True, timeout=2.0,
        )
        if result.returncode != 0:
            print(f"[hammerspoon] hs exited {result.returncode}: "
                  f"{result.stderr.strip()}", flush=True)
            return False
        out = (result.stdout or "").strip()
        if not out.startswith("ok"):
            # 'no-active' / 'no-spaces' / unexpected — surface it so we
            # can tell apart "worked" from "silently did nothing".
            print(f"[hammerspoon] skipped: {out!r}", flush=True)
            return False
        # out is 'ok:<from>-><to>' — handy to see which Space we moved to.
        print(f"[hammerspoon] {direction}: {out}", flush=True)
        return True
    except Exception as e:
        print(f"[hammerspoon] error: {e}", flush=True)
        return False

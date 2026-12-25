"""Switch macOS Spaces via private CoreGraphics APIs (no Ctrl+Arrow needed).

WARNING: These symbols are undocumented. They work on macOS 10.14 – 15 as of
writing, but Apple may remove or rename them in any future release.
"""
from __future__ import annotations

import ctypes
from typing import Optional

_SKYLIGHT_PATH = "/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight"
_CG_PATH = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
_CF_PATH = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"

_LOAD_ERROR: Optional[str] = None

def _try_load_cgs():
    """Load the CGS private symbols from whichever framework hosts them
    on this macOS version (SkyLight on 10.14+, CoreGraphics on older).
    Returns the loaded lib on success, or None.
    """
    global _LOAD_ERROR
    last = None
    for path in (_SKYLIGHT_PATH, _CG_PATH):
        try:
            lib = ctypes.CDLL(path)
            lib.CGSMainConnectionID.restype = ctypes.c_int
            lib.CGSMainConnectionID.argtypes = []
            lib.CGSCopyManagedDisplaySpaces.restype = ctypes.c_void_p
            lib.CGSCopyManagedDisplaySpaces.argtypes = [ctypes.c_int]
            try:
                lib._CGSGetActiveSpace.restype = ctypes.c_uint64
                lib._CGSGetActiveSpace.argtypes = [ctypes.c_int]
            except AttributeError:
                lib.CGSGetActiveSpace.restype = ctypes.c_uint64
                lib.CGSGetActiveSpace.argtypes = [ctypes.c_int]
                lib._CGSGetActiveSpace = lib.CGSGetActiveSpace
            lib.CGSManagedDisplaySetCurrentSpace.restype = None
            lib.CGSManagedDisplaySetCurrentSpace.argtypes = [
                ctypes.c_int, ctypes.c_void_p, ctypes.c_uint64,
            ]
            # Optional display/hide pair — may not exist on all versions.
            for name in ("CGSShowSpaces", "CGSHideSpaces"):
                try:
                    fn = getattr(lib, name)
                    fn.restype = None
                    fn.argtypes = [ctypes.c_int, ctypes.c_void_p]
                except AttributeError:
                    pass
            print(f"[spaces] using {path}", flush=True)
            return lib
        except Exception as e:
            last = f"{path}: {type(e).__name__}: {e}"
    _LOAD_ERROR = last
    return None


try:
    _cf = ctypes.CDLL(_CF_PATH)
    _cg = _try_load_cgs()

    # --- CoreFoundation helpers ---
    _cf.CFArrayGetCount.restype = ctypes.c_long
    _cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]

    _cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    _cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]

    _cf.CFDictionaryGetValue.restype = ctypes.c_void_p
    _cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

    _cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    _cf.CFStringCreateWithCString.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32,
    ]

    _cf.CFNumberGetValue.restype = ctypes.c_bool
    _cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]

    _cf.CFRelease.restype = None
    _cf.CFRelease.argtypes = [ctypes.c_void_p]

    _cf.CFNumberCreate.restype = ctypes.c_void_p
    _cf.CFNumberCreate.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    _cf.CFArrayCreate.restype = ctypes.c_void_p
    _cf.CFArrayCreate.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_long, ctypes.c_void_p,
    ]
    # Address of kCFTypeArrayCallBacks.
    _kCFTypeArrayCallBacks = ctypes.c_void_p.in_dll(_cf, "kCFTypeArrayCallBacks")

    _HAVE = _cg is not None
except Exception as e:
    _LOAD_ERROR = f"{type(e).__name__}: {e}"
    _HAVE = False


_CF_STRING_ENCODING_UTF8 = 0x08000100
_CF_NUMBER_SINT64 = 4


def _cfstr(s: str) -> int:
    return _cf.CFStringCreateWithCString(None, s.encode("utf-8"), _CF_STRING_ENCODING_UTF8)


def _cfarray_u64(ids: list[int]):
    """Create a CFArray of CFNumbers (sInt64) holding the given space ids."""
    nums = []
    for sid in ids:
        v = ctypes.c_uint64(sid)
        num = _cf.CFNumberCreate(None, _CF_NUMBER_SINT64, ctypes.byref(v))
        nums.append(num)
    arr_type = ctypes.c_void_p * len(nums)
    buf = arr_type(*nums)
    arr = _cf.CFArrayCreate(None, buf, len(nums),
                            ctypes.addressof(_kCFTypeArrayCallBacks))
    # CFArrayCreate retains the elements, so we can release ours.
    for n in nums:
        _cf.CFRelease(n)
    return arr


def _get_u64(num_ref) -> Optional[int]:
    val = ctypes.c_uint64(0)
    ok = _cf.CFNumberGetValue(num_ref, _CF_NUMBER_SINT64, ctypes.byref(val))
    return val.value if ok else None


def switch_space(direction: str) -> bool:
    """direction: 'left' or 'right'. Returns True on success."""
    if not _HAVE:
        print(f"[spaces] private APIs unavailable: {_LOAD_ERROR}", flush=True)
        return False

    k_spaces = k_id64 = k_disp_id = k_type = None
    displays = None
    try:
        cid = _cg.CGSMainConnectionID()
        active_sid = _cg._CGSGetActiveSpace(cid)
        displays = _cg.CGSCopyManagedDisplaySpaces(cid)
        if not displays:
            print("[spaces] CGSCopyManagedDisplaySpaces returned null", flush=True)
            return False

        k_spaces = _cfstr("Spaces")
        k_id64 = _cfstr("id64")
        k_disp_id = _cfstr("Display Identifier")
        k_type = _cfstr("type")

        n = _cf.CFArrayGetCount(displays)
        for i in range(n):
            display_dict = _cf.CFArrayGetValueAtIndex(displays, i)
            spaces_arr = _cf.CFDictionaryGetValue(display_dict, k_spaces)
            if not spaces_arr:
                continue

            # Keep only user desktop spaces (type 0). type 4 = fullscreen app,
            # others are system spaces. Skipping these makes left/right swipes
            # behave as "next/prev desktop" instead of jumping into Safari.
            sids = []
            for j in range(_cf.CFArrayGetCount(spaces_arr)):
                space_dict = _cf.CFArrayGetValueAtIndex(spaces_arr, j)
                type_ref = _cf.CFDictionaryGetValue(space_dict, k_type)
                stype = _get_u64(type_ref) if type_ref else None
                if stype is not None and stype != 0:
                    continue
                id_ref = _cf.CFDictionaryGetValue(space_dict, k_id64)
                sid = _get_u64(id_ref) if id_ref else None
                if sid is not None:
                    sids.append(sid)

            if active_sid not in sids:
                # Might be currently on a fullscreen-app space; fall back to
                # switching to the first/last desktop in the user list.
                if not sids:
                    continue
                target_sid = sids[-1] if direction == "right" else sids[0]
                display_uuid = _cf.CFDictionaryGetValue(display_dict, k_disp_id)
                if not display_uuid:
                    continue
                _cg.CGSManagedDisplaySetCurrentSpace(cid, display_uuid, target_sid)
                print(f"[spaces] from non-desktop → {target_sid}", flush=True)
                return True

            idx = sids.index(active_sid)
            target_idx = idx + 1 if direction == "right" else idx - 1
            if target_idx < 0 or target_idx >= len(sids):
                print(f"[spaces] no {direction} space (at edge, {len(sids)} total)",
                      flush=True)
                return False
            target_sid = sids[target_idx]

            display_uuid = _cf.CFDictionaryGetValue(display_dict, k_disp_id)
            if not display_uuid:
                continue
            _cg.CGSManagedDisplaySetCurrentSpace(cid, display_uuid, target_sid)
            # Force WindowServer to actually compose the new space.
            show_arr = hide_arr = None
            try:
                if hasattr(_cg, "CGSShowSpaces") and hasattr(_cg, "CGSHideSpaces"):
                    show_arr = _cfarray_u64([target_sid])
                    hide_arr = _cfarray_u64([active_sid])
                    _cg.CGSShowSpaces(cid, show_arr)
                    _cg.CGSHideSpaces(cid, hide_arr)
            finally:
                for r in (show_arr, hide_arr):
                    if r:
                        _cf.CFRelease(r)
            print(f"[spaces] switched {direction}: {active_sid} → {target_sid}",
                  flush=True)
            return True

        print("[spaces] active space not found on any display", flush=True)
        return False
    except Exception as e:
        print(f"[spaces] error: {e}", flush=True)
        return False
    finally:
        for ref in (k_spaces, k_id64, k_disp_id, k_type, displays):
            if ref:
                try:
                    _cf.CFRelease(ref)
                except Exception:
                    pass

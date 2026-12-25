"""Verifies the stuck-button invariant.

We swap the CGEventPost sink with a recorder so this runs on any OS.
"""
import os
import sys
from unittest import mock

import pytest

# Force import even if Quartz is missing (CI, non-macOS).
sys.modules.setdefault("Quartz", mock.MagicMock())
sys.modules.setdefault("ApplicationServices", mock.MagicMock())

from src.input import macos_mouse as mm


@pytest.fixture
def recorder():
    events: list[str] = []

    def rec(_tap, ev):
        # Our mocked Quartz module returns MagicMocks; we can't inspect ev.type.
        # Instead piggyback on the call order by recording the caller's intent.
        events.append("evt")

    mm.set_poster(rec)
    yield events


def test_release_if_held_is_idempotent(recorder):
    m = mm.MouseAdapter()
    m.release_if_held()
    m.release_if_held()
    assert m.is_button_down is False


def test_start_drag_then_end_drag(recorder):
    m = mm.MouseAdapter()
    m.start_drag(10, 10)
    assert m.is_button_down
    m.end_drag(20, 20)
    assert m.is_button_down is False


def test_release_after_crash_style_exit(recorder):
    m = mm.MouseAdapter()
    m.start_drag(10, 10)
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        m.release_if_held()
    assert m.is_button_down is False


def test_start_drag_is_idempotent(recorder):
    m = mm.MouseAdapter()
    m.start_drag(10, 10)
    m.start_drag(10, 10)
    assert m.is_button_down
    m.end_drag(10, 10)
    assert m.is_button_down is False


def test_end_drag_without_start_is_noop(recorder):
    m = mm.MouseAdapter()
    m.end_drag(0, 0)
    assert m.is_button_down is False

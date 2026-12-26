from src.input.macos_hotkey import parse_combo, _HAVE_QUARTZ
import pytest


requires_quartz = pytest.mark.skipif(not _HAVE_QUARTZ, reason="needs Quartz")


@requires_quartz
def test_plain_key():
    kc, flags = parse_combo("left")
    assert kc == 123
    assert flags == 0


@requires_quartz
def test_ctrl_left():
    kc, flags = parse_combo("ctrl+left")
    assert kc == 123
    assert flags != 0


@requires_quartz
def test_multi_modifier():
    kc, flags = parse_combo("ctrl+option+shift+right")
    assert kc == 124
    # Three distinct bits set.
    assert bin(flags).count("1") >= 3


@requires_quartz
def test_case_and_space_tolerance():
    kc1, f1 = parse_combo("Ctrl + Option + Right")
    kc2, f2 = parse_combo("CTRL+option+right")
    assert kc1 == kc2 == 124
    assert f1 == f2


@requires_quartz
def test_f_key():
    kc, _ = parse_combo("f3")
    assert kc == 99


@requires_quartz
def test_unknown_token_returns_none():
    assert parse_combo("ctrl+blahblah") is None


@requires_quartz
def test_no_key_returns_none():
    assert parse_combo("ctrl+shift") is None


@requires_quartz
def test_aliases():
    kc_a, f_a = parse_combo("cmd+option+left")
    kc_b, f_b = parse_combo("command+alt+left")
    assert kc_a == kc_b and f_a == f_b

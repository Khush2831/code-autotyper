"""Unit tests for keymaps, action planning, TypingSession, and JobManager."""

import time
import unittest

from autotyper import (
    KeyCombo,
    MAX_WPM,
    PressKey,
    Sleep,
    TypeChar,
    TyperConfig,
    TypingSession,
    build_actions,
    estimate_duration,
    prepare_text,
    timing_for_wpm,
    wpm_to_char_delay,
)
from backends import DryRunBackend, Win32Backend, get_available_backends
from keymaps import SPECIAL_KEYCODES, US_ANSI_CHAR_MAP
from server import JobManager, UI_HTML_PATH


class TestKeymaps(unittest.TestCase):
    def test_all_95_printable_ascii_chars_mapped(self) -> None:
        expected = [chr(code) for code in range(0x20, 0x7F)]
        self.assertEqual(len(expected), 95)
        for ch in expected:
            self.assertIn(ch, US_ANSI_CHAR_MAP, f"Missing mapping for {ch!r}")
            keycode, needs_shift = US_ANSI_CHAR_MAP[ch]
            self.assertIsInstance(keycode, int)
            self.assertIsInstance(needs_shift, bool)

    def test_shift_flags_correct(self) -> None:
        self.assertEqual(US_ANSI_CHAR_MAP["a"][1], False)
        self.assertEqual(US_ANSI_CHAR_MAP["A"][1], True)
        self.assertEqual(US_ANSI_CHAR_MAP["9"][1], False)
        self.assertEqual(US_ANSI_CHAR_MAP["("][1], True)
        self.assertEqual(US_ANSI_CHAR_MAP["("][0], US_ANSI_CHAR_MAP["9"][0])
        self.assertEqual(US_ANSI_CHAR_MAP["{"][0], US_ANSI_CHAR_MAP["["][0])
        self.assertIn("delete", SPECIAL_KEYCODES)
        self.assertIn("home", SPECIAL_KEYCODES)


class TestPrepareText(unittest.TestCase):
    def test_normalizes_crlf_and_smart_quotes(self) -> None:
        raw = "print(\u201chello\u201d)\r\n\treturn\u00a0\u2018ok\u2019\r"
        lines, warnings = prepare_text(raw, normalize_ascii=True, keep_tabs=False, tab_size=4)
        self.assertEqual(lines, ['print("hello")', "    return 'ok'", ""])
        self.assertEqual(warnings, [])

    def test_warns_on_remaining_non_ascii(self) -> None:
        lines, warnings = prepare_text("x = 'café'", normalize_ascii=True)
        self.assertEqual(lines, ["x = 'café'"])
        self.assertEqual(len(warnings), 1)
        self.assertIn("non-ASCII", warnings[0])

    def test_keep_tabs_preserves_literal_tabs(self) -> None:
        lines, _ = prepare_text("all:\n\techo hi", keep_tabs=True)
        self.assertEqual(lines, ["all:", "\techo hi"])


class TestBuildActions(unittest.TestCase):
    def test_vscode_mode_win_clears_indent_and_dismisses_autocomplete(self) -> None:
        cfg = TyperConfig(mode="vscode", remote_os="win", char_delay=0.05, natural_pacing=False)
        actions = build_actions(["if True:", "    pass"], cfg)

        key_events = [a for a in actions if not isinstance(a, Sleep)]
        enter_idx = key_events.index(PressKey("enter"))
        self.assertEqual(key_events[enter_idx - 1], PressKey("esc"))
        self.assertEqual(
            key_events[enter_idx + 1 : enter_idx + 4],
            [
                PressKey("home"),
                KeyCombo(("shift", "end")),
                PressKey("delete"),
            ],
        )

    def test_vscode_mode_mac_uses_cmd_left_and_shift_right(self) -> None:
        cfg = TyperConfig(mode="vscode", remote_os="mac", natural_pacing=False)
        actions = build_actions(["a", "b"], cfg)
        combos = [a for a in actions if isinstance(a, KeyCombo)]
        self.assertEqual(
            combos,
            [
                KeyCombo(("cmd", "left")),
                KeyCombo(("cmd", "shift", "right")),
            ],
        )

    def test_eof_strip_autoclose_handles_brackets_and_triple_quotes(self) -> None:
        cfg = TyperConfig(
            mode="vscode",
            eof_strip_autoclose=True,
            natural_pacing=False,
        )
        actions = build_actions(['f("{"""'], cfg)
        non_sleep = [a for a in actions if not isinstance(a, Sleep)]
        self.assertEqual(
            non_sleep,
            [
                TypeChar("f"),
                TypeChar("("),
                PressKey("delete"),
                TypeChar('"'),
                PressKey("delete"),
                TypeChar("{"),
                PressKey("delete"),
                TypeChar('"'),
                PressKey("delete"),
                TypeChar('"'),
                PressKey("delete"),
                TypeChar('"'),
                PressKey("delete"),
                PressKey("delete"),
                PressKey("delete"),
            ],
        )

    def test_raw_mode_emits_only_chars_and_enter(self) -> None:
        cfg = TyperConfig(mode="raw", char_delay=0.05, symbol_delay=0.02, natural_pacing=False)
        actions = build_actions(["a(", "b"], cfg)
        non_sleep = [a for a in actions if not isinstance(a, Sleep)]
        self.assertEqual(
            non_sleep,
            [TypeChar("a"), TypeChar("("), PressKey("enter"), TypeChar("b")],
        )
        sleeps = [a.seconds for a in actions if isinstance(a, Sleep)]
        self.assertAlmostEqual(sleeps[0], 0.05)
        self.assertAlmostEqual(sleeps[1], 0.07)

    def test_natural_pacing_and_wpm_helpers(self) -> None:
        delay = wpm_to_char_delay(120.0, key_dwell=0.020)
        self.assertAlmostEqual(delay, 0.080)
        cfg = TyperConfig(mode="raw", char_delay=0.05, natural_pacing=True, seed=42)
        actions = build_actions(["abcdef"], cfg)
        sleeps = [a.seconds for a in actions if isinstance(a, Sleep)]
        self.assertGreater(len(set(sleeps)), 1)
        self.assertGreater(estimate_duration(actions), 0.0)

    def test_high_wpm_scales_up_to_2000(self) -> None:
        self.assertEqual(MAX_WPM, 2000.0)
        cd_slow, dwell_slow, shift_slow, _, _ = timing_for_wpm(100.0)
        cd_fast, dwell_fast, shift_fast, _, _ = timing_for_wpm(2000.0)
        self.assertLess(cd_fast, cd_slow)
        self.assertLess(dwell_fast, dwell_slow)
        self.assertLess(shift_fast, shift_slow)


class TestSessionAndServer(unittest.TestCase):
    def test_dryrun_session_executes_and_completes(self) -> None:
        backend = DryRunBackend()
        cfg = TyperConfig(mode="raw", backend="dryrun", countdown=0, natural_pacing=False)
        session = TypingSession(cfg, backend=backend)
        ok = session.run_text("x = 1\ny = 2", enable_hotkeys=False)
        self.assertTrue(ok)
        self.assertEqual(session.status.state, "completed")
        self.assertEqual(session.status.lines_total, 2)
        self.assertEqual(
            backend.events,
            [
                ("char", "x"),
                ("char", " "),
                ("char", "="),
                ("char", " "),
                ("char", "1"),
                ("key", "enter"),
                ("char", "y"),
                ("char", " "),
                ("char", "="),
                ("char", " "),
                ("char", "2"),
            ],
        )

    def test_job_manager_runs_dryrun_job(self) -> None:
        mgr = JobManager()
        status_code, resp = mgr.start_job(
            {
                "code": "print(1)",
                "mode": "raw",
                "backend": "dryrun",
                "countdown": 0,
                "wpm": 100,
            }
        )
        self.assertEqual(status_code, 202)
        self.assertTrue(resp["ok"])

        for _ in range(50):
            st = mgr.get_status()
            if st["state"] == "completed":
                break
            time.sleep(0.01)

        st = mgr.get_status()
        self.assertEqual(st["state"], "completed")
        self.assertEqual(st["percent"], 100.0)

    def test_cross_platform_assets_and_win32_keys(self) -> None:
        self.assertTrue(UI_HTML_PATH.is_file())
        self.assertIn("auto", get_available_backends())
        for key in ("enter", "esc", "home", "end", "delete", "backspace", "shift", "cmd", "left", "right"):
            self.assertIn(key, Win32Backend._VK_MAP)
            self.assertIn(key, SPECIAL_KEYCODES)


if __name__ == "__main__":
    unittest.main()

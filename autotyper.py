#!/usr/bin/env python3
"""
Code Autotyper for Remote Desktop + VS Code.

Types source code character-by-character using OS-level virtual keycode events
(macOS Quartz CGEvent by default, with pynput fallback), handling Remote Desktop
scancode timing and VS Code editor formatting quirks without using clipboard paste.

Can be used as:
  1. A CLI tool:             python3 autotyper.py path/to/file.py
  2. A local HTTP JSON API:  python3 autotyper.py --serve --port 8765
  3. An importable library:  from autotyper import TypingSession, TyperConfig

Controls while running in CLI mode:
  F8  - Pause / Resume typing
  F9  - Emergency Stop
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple, Union

from backends import DryRunBackend, KeyBackend, create_backend, start_hotkey_listener


# Shifted symbols get a slightly longer post-key settle time for RDP stability.
SHIFTED_SYMBOLS = set('~!@#$%^&*()_+{}|:"<>?')

# Characters that VS Code auto-closes when typing into an editor.
VS_CODE_AUTOCLOSE_OPENERS = set('([{"\'`')

# Smart punctuation / invisible characters commonly dropped or mangled over RDP.
ASCII_REPLACEMENTS = {
    "\u2018": "'",   # left single quote
    "\u2019": "'",   # right single quote
    "\u201c": '"',   # left double quote
    "\u201d": '"',   # right double quote
    "\u00a0": " ",   # non-breaking space
    "\u200b": "",    # zero-width space
    "\ufeff": "",    # BOM
}


@dataclass(frozen=True)
class TypeChar:
    char: str


@dataclass(frozen=True)
class PressKey:
    key: str


@dataclass(frozen=True)
class KeyCombo:
    keys: Tuple[str, ...]


@dataclass(frozen=True)
class Sleep:
    seconds: float


Action = Union[TypeChar, PressKey, KeyCombo, Sleep]


@dataclass(frozen=True)
class TyperConfig:
    mode: str = "vscode"               # "vscode" or "raw"
    remote_os: str = "win"             # "win" (Windows/Linux) or "mac"
    backend: str = "auto"              # "auto", "quartz", "pynput", "dryrun"
    char_delay: float = 0.055          # base inter-key delay in seconds
    key_dwell: float = 0.020           # key hold duration (key_down -> key_up)
    shift_settle: float = 0.025        # settle time around Shift/modifier edges for RDP
    symbol_delay: float = 0.025        # extra pause after shifted punctuation
    newline_delay: float = 0.16        # settle delay after pressing Enter
    key_step_delay: float = 0.045      # delay between helper editor keys
    natural_pacing: bool = True        # apply smooth timing variance for natural cadence
    jitter_ratio: float = 0.25         # +/- timing variance when natural_pacing=True
    tab_size: int = 4                  # spaces per tab when expanding tabs
    keep_tabs: bool = False            # keep literal Tab keystrokes instead of spaces
    clear_auto_indent: bool = True     # clear VS Code auto-inserted indent on new lines
    dismiss_autocomplete: bool = True  # press Esc before Enter so IntelliSense doesn't intercept
    eof_strip_autoclose: bool = False  # press Forward Delete after openers (new/EOF files only)
    normalize_ascii: bool = True       # convert smart quotes / NBSP to plain ASCII
    countdown: int = 5                 # seconds before typing begins
    seed: Optional[int] = None         # optional RNG seed for deterministic testing


@dataclass
class SessionStatus:
    state: str = "idle"  # idle, countdown, typing, paused, completed, stopped, error
    current_action: int = 0
    total_actions: int = 0
    lines_total: int = 0
    chars_total: int = 0
    countdown_remaining: int = 0
    estimated_seconds: float = 0.0
    backend: str = ""
    error: Optional[str] = None

    def to_dict(self) -> dict:
        pct = (
            round((self.current_action / self.total_actions) * 100.0, 1)
            if self.total_actions > 0
            else 0.0
        )
        return {
            "state": self.state,
            "current_action": self.current_action,
            "total_actions": self.total_actions,
            "percent": pct,
            "lines_total": self.lines_total,
            "chars_total": self.chars_total,
            "countdown_remaining": self.countdown_remaining,
            "estimated_seconds": round(self.estimated_seconds, 1),
            "backend": self.backend,
            "error": self.error,
        }


MAX_WPM = 2000.0


def wpm_to_char_delay(wpm: float, key_dwell: float = 0.020) -> float:
    """Convert target WPM (assuming 5 chars/word) into inter-key delay."""
    cps = (wpm * 5.0) / 60.0
    return max(0.001, (1.0 / cps) - key_dwell)


def timing_for_wpm(wpm: float) -> Tuple[float, float, float, float, float]:
    """
    Compute (char_delay, key_dwell, shift_settle, symbol_delay, key_step_delay)
    for a target WPM (up to 2000 WPM). Keeps RDP-safe defaults at normal speeds
    (<= 250 WPM) and scales dwell/settle times proportionally at high speeds.
    """
    clamped = min(max(wpm, 1.0), MAX_WPM)
    period = 60.0 / (clamped * 5.0)  # total seconds per character
    if clamped <= 250.0:
        key_dwell = 0.020
        shift_settle = 0.025
        symbol_delay = 0.025
        key_step_delay = 0.045
        char_delay = max(0.005, period - key_dwell)
    else:
        key_dwell = max(0.002, min(0.020, period * 0.35))
        char_delay = max(0.001, period - key_dwell)
        scale = 250.0 / clamped
        shift_settle = max(0.004, 0.025 * scale)
        symbol_delay = max(0.003, 0.025 * scale)
        key_step_delay = max(0.012, 0.045 * scale)
    return char_delay, key_dwell, shift_settle, symbol_delay, key_step_delay


def prepare_text(
    text: str,
    *,
    normalize_ascii: bool = True,
    keep_tabs: bool = False,
    tab_size: int = 4,
) -> Tuple[List[str], List[str]]:
    """
    Normalize source code for reliable keystroke typing.

    Returns:
        (lines, warnings)
    """
    warnings: List[str] = []

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")

    if normalize_ascii:
        for src, dst in ASCII_REPLACEMENTS.items():
            if src in normalized:
                normalized = normalized.replace(src, dst)

    if not keep_tabs and "\t" in normalized:
        normalized = normalized.replace("\t", " " * tab_size)

    non_ascii = sorted({ch for ch in normalized if ord(ch) > 127})
    if non_ascii:
        preview = ", ".join(repr(ch) for ch in non_ascii[:8])
        warnings.append(
            f"Found {len(non_ascii)} non-ASCII character(s) ({preview}). "
            "Some Remote Desktop clients drop non-ASCII keystrokes."
        )

    lines = normalized.split("\n")
    return lines, warnings


def build_actions(lines: Sequence[str], config: TyperConfig) -> List[Action]:
    """
    Build a sequence of keyboard/timing actions for the given lines.
    """
    actions: List[Action] = []
    use_vscode_helpers = config.mode == "vscode"
    rng = random.Random(config.seed)

    def jitter(base: float) -> float:
        if not config.natural_pacing or base <= 0:
            return base
        factor = rng.uniform(1.0 - config.jitter_ratio, 1.0 + config.jitter_ratio)
        return max(0.001, base * factor)

    for line_idx, line in enumerate(lines):
        if line_idx > 0:
            if use_vscode_helpers and config.dismiss_autocomplete:
                actions.append(PressKey("esc"))
                actions.append(Sleep(config.key_step_delay))

            actions.append(PressKey("enter"))
            actions.append(Sleep(jitter(config.newline_delay)))

            if use_vscode_helpers and config.clear_auto_indent:
                # Newline-safe auto-indent clearing:
                # Right after Enter, cursor sits at the end of any auto-inserted
                # whitespace (col N). A SINGLE Home (or Cmd+Left on macOS) always
                # moves to col 0 (even in Smart Home editors — pressing Home twice
                # would toggle back to col N!). Then Shift+End selects all N
                # spaces, and Forward Delete removes them without ever touching
                # the previous newline (safe no-op if N == 0 at EOF).
                if config.remote_os == "mac":
                    actions.append(KeyCombo(("cmd", "left")))
                    actions.append(Sleep(config.key_step_delay))
                    actions.append(KeyCombo(("cmd", "shift", "right")))
                    actions.append(Sleep(config.key_step_delay))
                else:
                    actions.append(PressKey("home"))
                    actions.append(Sleep(config.key_step_delay))
                    actions.append(KeyCombo(("shift", "end")))
                    actions.append(Sleep(config.key_step_delay))
                actions.append(PressKey("delete"))
                actions.append(Sleep(config.key_step_delay))

        for char_idx, ch in enumerate(line):
            if ch == "\t":
                actions.append(PressKey("tab"))
                actions.append(Sleep(jitter(config.char_delay)))
                continue

            actions.append(TypeChar(ch))

            if use_vscode_helpers and config.eof_strip_autoclose and ch in VS_CODE_AUTOCLOSE_OPENERS:
                # At EOF in a new file, Forward Delete removes any auto-inserted
                # closing bracket/quote and is a safe no-op if nothing was inserted.
                # For Python triple quotes ("""), VS Code may insert 3 closing quotes
                # on the 3rd quote, so issue 3 Forward Deletes on a triple-quote run.
                delete_count = 1
                if (
                    ch in ('"', "'")
                    and char_idx >= 2
                    and line[char_idx - 1] == ch
                    and line[char_idx - 2] == ch
                ):
                    delete_count = 3
                for _ in range(delete_count):
                    actions.append(Sleep(config.key_step_delay))
                    actions.append(PressKey("delete"))

            delay = config.char_delay
            if ch in SHIFTED_SYMBOLS:
                delay += config.symbol_delay
            elif ch == " ":
                delay *= 0.85
            actions.append(Sleep(jitter(delay)))

    return actions


def estimate_duration(actions: Sequence[Action], key_dwell: float = 0.020) -> float:
    sleep_time = sum(a.seconds for a in actions if isinstance(a, Sleep))
    key_time = sum(key_dwell for a in actions if not isinstance(a, Sleep))
    return sleep_time + key_time


class TypingSession:
    """
    Executes a typing job with pause/resume/stop control and live status tracking.
    Usable directly from CLI, Python library consumers, or the local HTTP API.
    """

    def __init__(
        self,
        config: TyperConfig,
        backend: Optional[KeyBackend] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.config = config
        self.backend = backend or create_backend(config.backend)
        self._on_log = on_log
        self._paused = threading.Event()
        self._stopped = threading.Event()
        self._rng = random.Random(config.seed)
        self.status = SessionStatus(backend=self.backend.name)

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def pause(self) -> None:
        if not self._paused.is_set() and self.status.state in ("countdown", "typing"):
            self._paused.set()
            self.status.state = "paused"
            self._log("[PAUSED] Press F8 or call /resume to continue, F9 or /stop to abort.")

    def resume(self) -> None:
        if self._paused.is_set():
            self._paused.clear()
            self.status.state = "typing"
            self._log("[RESUMED] Continuing typing...")

    def toggle_pause(self) -> None:
        if self._paused.is_set():
            self.resume()
        else:
            self.pause()

    def stop(self) -> None:
        self._stopped.set()
        self._paused.clear()
        if self.status.state not in ("completed", "error"):
            self.status.state = "stopped"
        self._log("[STOPPED] Typing aborted.")

    def _sample_dwell(self) -> float:
        base = self.config.key_dwell
        if not self.config.natural_pacing or base <= 0:
            return base
        return max(0.002, base * self._rng.uniform(0.75, 1.35))

    def _sleep_interruptible(self, seconds: float) -> bool:
        if isinstance(self.backend, DryRunBackend):
            return not self._stopped.is_set()

        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self._stopped.is_set():
                return False
            while self._paused.is_set():
                if self._stopped.is_set():
                    return False
                time.sleep(0.05)
                deadline = time.monotonic() + min(seconds, 0.05)
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(remaining, 0.02))
        return not self._stopped.is_set()

    def run_text(self, text: str, enable_hotkeys: bool = True) -> bool:
        lines, warnings = prepare_text(
            text,
            normalize_ascii=self.config.normalize_ascii,
            keep_tabs=self.config.keep_tabs,
            tab_size=self.config.tab_size,
        )
        for warning in warnings:
            self._log(f"Warning: {warning}")

        actions = build_actions(lines, self.config)
        self.status.lines_total = len(lines)
        self.status.chars_total = sum(len(line) for line in lines)
        self.status.total_actions = len(actions)
        self.status.estimated_seconds = estimate_duration(actions, key_dwell=self.config.key_dwell)
        self.status.current_action = 0

        return self.run_actions(actions, enable_hotkeys=enable_hotkeys)

    def run_actions(self, actions: Sequence[Action], enable_hotkeys: bool = True) -> bool:
        hotkey_handle = None
        if enable_hotkeys and not isinstance(self.backend, DryRunBackend):
            hotkey_handle = start_hotkey_listener(self.toggle_pause, self.stop)
            if hotkey_handle is None:
                self._log("Warning: Global hotkeys unavailable. Use UI Stop button or Ctrl+C.")

        try:
            if self.config.countdown > 0:
                self.status.state = "countdown"
                self._log(
                    "Focus your target editor window now. "
                    "Controls: [F8] Pause/Resume | [F9] Emergency Stop"
                )
                for remaining in range(self.config.countdown, 0, -1):
                    self.status.countdown_remaining = remaining
                    if self._stopped.is_set():
                        self.status.state = "stopped"
                        return False
                    self._log(f"Starting in {remaining}...")
                    if not self._sleep_interruptible(1.0):
                        self.status.state = "stopped"
                        return False
                self.status.countdown_remaining = 0

            self.status.state = "typing"
            self._log(f"Typing started (backend: {self.backend.name})...")

            for idx, action in enumerate(actions, start=1):
                if self._stopped.is_set():
                    self.status.state = "stopped"
                    return False
                while self._paused.is_set():
                    if self._stopped.is_set():
                        self.status.state = "stopped"
                        return False
                    time.sleep(0.05)

                dwell = self._sample_dwell()
                if isinstance(action, TypeChar):
                    self.backend.type_char(action.char, dwell, self.config.shift_settle)
                elif isinstance(action, PressKey):
                    self.backend.press_key(action.key, dwell)
                elif isinstance(action, KeyCombo):
                    self.backend.press_combo(action.keys, dwell, self.config.shift_settle)
                elif isinstance(action, Sleep):
                    if not self._sleep_interruptible(action.seconds):
                        self.status.state = "stopped"
                        return False

                self.status.current_action = idx

            self.status.state = "completed"
            self._log("Typing complete.")
            return True
        except Exception as exc:
            self.status.state = "error"
            self.status.error = str(exc)
            raise
        finally:
            self.status.countdown_remaining = 0
            if hotkey_handle is not None:
                hotkey_handle.stop()


def read_input_source(file_arg: Optional[str], use_clipboard: bool) -> str:
    if use_clipboard:
        try:
            result = subprocess.run(
                ["pbpaste"],
                check=True,
                capture_output=True,
                text=True,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                "--clipboard uses 'pbpaste' (macOS). Pass a file path instead on other OSes."
            ) from exc
        return result.stdout

    if file_arg == "-":
        return sys.stdin.read()

    if not file_arg:
        raise RuntimeError(
            "Provide an input file path, '-' for stdin, --clipboard, or --serve."
        )

    path = Path(file_arg)
    if not path.is_file():
        raise RuntimeError(f"File not found: {path}")
    return path.read_text(encoding="utf-8")


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Type code reliably into VS Code over Remote Desktop using OS-level "
            "virtual keycode events."
        )
    )
    parser.add_argument(
        "file",
        nargs="?",
        help="Path to source code file to type (or '-' to read from stdin).",
    )
    parser.add_argument(
        "--clipboard",
        action="store_true",
        help="Read code from the local macOS clipboard (via pbpaste) and type it out.",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Run a local-only (127.0.0.1) HTTP JSON API for integrating with an external app.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for --serve local HTTP API (default: 8765).",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "quartz", "win32", "pynput", "dryrun"),
        default="auto",
        help=(
            "Keystroke injection backend. 'auto' selects Quartz on macOS, native "
            "Win32 SendInput on Windows, and pynput on Linux."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=("vscode", "raw"),
        default="vscode",
        help=(
            "'vscode' (default): dismisses IntelliSense before Enter and clears "
            "auto-inserted indentation. 'raw': sends characters and Enter as-is."
        ),
    )
    parser.add_argument(
        "--remote-os",
        choices=("win", "mac"),
        default="win",
        help="OS running on the remote desktop ('win' for Windows/Linux, 'mac' for macOS).",
    )
    speed_group = parser.add_mutually_exclusive_group()
    speed_group.add_argument(
        "--wpm",
        type=float,
        default=None,
        help="Target typing speed in words per minute (e.g. 80-140). Overrides --cps.",
    )
    speed_group.add_argument(
        "--cps",
        type=float,
        default=16.0,
        help="Target typing speed in characters per second (default: 16).",
    )
    parser.add_argument(
        "--fixed-pacing",
        action="store_true",
        help="Disable smooth inter-key timing variance (use fixed intervals).",
    )
    parser.add_argument(
        "--newline-delay",
        type=float,
        default=0.14,
        help="Delay in seconds after pressing Enter (default: 0.14).",
    )
    parser.add_argument(
        "--tab-size",
        type=int,
        default=4,
        help="Spaces per tab when expanding tabs (default: 4).",
    )
    parser.add_argument(
        "--keep-tabs",
        action="store_true",
        help="Send literal Tab keys instead of expanding tabs to spaces (Makefiles/Go).",
    )
    parser.add_argument(
        "--no-clear-indent",
        action="store_true",
        help="Disable auto-indent clearing on new lines in vscode mode.",
    )
    parser.add_argument(
        "--no-dismiss-autocomplete",
        action="store_true",
        help="Do not press Esc before Enter in vscode mode.",
    )
    parser.add_argument(
        "--eof-strip-autoclose",
        action="store_true",
        help=(
            "Press Forward Delete right after (, [, {, \", ', ` to remove VS Code "
            "auto-inserted closing characters. Use ONLY when typing into a new/empty "
            "file or at EOF."
        ),
    )
    parser.add_argument(
        "--no-normalize-ascii",
        action="store_true",
        help="Do not convert smart quotes or non-breaking spaces to plain ASCII.",
    )
    parser.add_argument(
        "--countdown",
        type=int,
        default=5,
        help="Countdown seconds before typing begins (default: 5).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview normalized code, warnings, and estimated time without typing.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)

    if args.serve:
        from server import run_server

        run_server(port=args.port)
        return 0

    if args.wpm is not None:
        if args.wpm <= 0 or args.wpm > MAX_WPM:
            print(f"Error: --wpm must be between 1 and {int(MAX_WPM)}.", file=sys.stderr)
            return 2
        char_delay, key_dwell, shift_settle, symbol_delay, key_step_delay = timing_for_wpm(args.wpm)
    else:
        if args.cps <= 0:
            print("Error: --cps must be greater than 0.", file=sys.stderr)
            return 2
        char_delay, key_dwell, shift_settle, symbol_delay, key_step_delay = timing_for_wpm(
            min(args.cps * 12.0, MAX_WPM)
        )

    try:
        raw_text = read_input_source(args.file, args.clipboard)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if not raw_text:
        print("Error: Input is empty; nothing to type.", file=sys.stderr)
        return 2

    config = TyperConfig(
        mode=args.mode,
        remote_os=args.remote_os,
        backend="dryrun" if args.dry_run else args.backend,
        char_delay=char_delay,
        key_dwell=key_dwell,
        shift_settle=shift_settle,
        symbol_delay=symbol_delay,
        key_step_delay=key_step_delay,
        newline_delay=args.newline_delay,
        natural_pacing=not args.fixed_pacing,
        tab_size=args.tab_size,
        keep_tabs=args.keep_tabs,
        clear_auto_indent=not args.no_clear_indent,
        dismiss_autocomplete=not args.no_dismiss_autocomplete,
        eof_strip_autoclose=args.eof_strip_autoclose,
        normalize_ascii=not args.no_normalize_ascii,
        countdown=args.countdown,
    )

    lines, warnings = prepare_text(
        raw_text,
        normalize_ascii=config.normalize_ascii,
        keep_tabs=config.keep_tabs,
        tab_size=config.tab_size,
    )
    actions = build_actions(lines, config)
    est_sec = estimate_duration(actions, key_dwell=config.key_dwell)

    print(
        f"Prepared {len(lines)} line(s), {sum(len(l) for l in lines)} character(s) | "
        f"Mode: {config.mode} | Remote OS: {config.remote_os} | "
        f"Backend: {config.backend} | Est. time: ~{est_sec:.1f}s"
    )
    for w in warnings:
        print(f"Warning: {w}", file=sys.stderr)

    if config.mode == "vscode" and not config.eof_strip_autoclose:
        print(
            "Tip: If remote VS Code has auto-closing brackets/quotes enabled on a new file, "
            "pass --eof-strip-autoclose (or disable autoClosingBrackets/Quotes in VS Code)."
        )

    if args.dry_run:
        print("\n--- DRY RUN PREVIEW ---")
        for i, line in enumerate(lines, start=1):
            print(f"{i:4d} | {line}")
        print(f"--- Total actions: {len(actions)} ---")
        return 0

    try:
        session = TypingSession(config, on_log=lambda m: print(m, flush=True))
        completed = session.run_actions(actions, enable_hotkeys=True)
        return 0 if completed else 1
    except KeyboardInterrupt:
        print("\nInterrupted by Ctrl+C.", flush=True)
        return 1
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

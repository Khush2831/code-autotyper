#!/usr/bin/env python3
"""
Quick runner for staging and typing code into Remote Desktop VS Code.

Default workflow:
  1. Put/send code into input_code.txt (exact formatting preserved).
  2. Run: python3 run.py
     - Shows a preview, line/char count, and estimated duration.
     - Waits for confirmation, then counts down 10 seconds before typing.
  3. Pass --yes to skip the interactive confirmation prompt (e.g., after
     confirming in chat).
  4. Pass --ui to open the local Web UI on http://127.0.0.1:8765.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from autotyper import (
    MAX_WPM,
    TyperConfig,
    TypingSession,
    build_actions,
    estimate_duration,
    prepare_text,
    timing_for_wpm,
)

DEFAULT_INPUT_FILE = Path(__file__).resolve().parent / "input_code.txt"


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Stage & confirm autotyping into Remote Desktop VS Code (10s countdown)."
    )
    parser.add_argument(
        "file",
        nargs="?",
        default=str(DEFAULT_INPUT_FILE),
        help="File to type (default: input_code.txt).",
    )
    parser.add_argument(
        "--countdown",
        type=int,
        default=10,
        help="Countdown in seconds after confirmation (default: 10).",
    )
    parser.add_argument(
        "--wpm",
        type=float,
        default=95.0,
        help="Target typing speed in WPM (default: 95).",
    )
    parser.add_argument(
        "--mode",
        choices=("vscode", "raw"),
        default="vscode",
        help="Editor mode (default: vscode).",
    )
    parser.add_argument(
        "--remote-os",
        choices=("win", "mac"),
        default="win",
        help="Remote desktop OS: 'win' (Windows/Linux) or 'mac' (default: win).",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "quartz", "pynput"),
        default="auto",
        help="Keystroke backend (default: auto -> quartz with FlagsChanged).",
    )
    parser.add_argument(
        "--no-strip-autoclose",
        action="store_true",
        help="Disable EOF auto-close bracket/quote stripping.",
    )
    parser.add_argument(
        "--no-clear-indent",
        action="store_true",
        help="Disable VS Code auto-indent clearing.",
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Skip interactive confirmation prompt and start countdown immediately.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show preview only without typing.",
    )
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Start the local Web UI server at http://127.0.0.1:8765.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for --ui server (default: 8765).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)

    if args.ui:
        from server import run_server

        print(f"Open in browser: http://127.0.0.1:{args.port}", flush=True)
        run_server(port=args.port)
        return 0

    path = Path(args.file)
    if not path.is_file():
        print(f"Error: File not found: {path}", file=sys.stderr)
        return 2

    raw_text = path.read_text(encoding="utf-8")
    if not raw_text:
        print(f"Error: {path} is empty.", file=sys.stderr)
        return 2

    if args.wpm <= 0 or args.wpm > MAX_WPM:
        print(f"Error: --wpm must be between 1 and {int(MAX_WPM)}.", file=sys.stderr)
        return 2

    char_delay, key_dwell, shift_settle, symbol_delay, key_step_delay = timing_for_wpm(args.wpm)
    config = TyperConfig(
        mode=args.mode,
        remote_os=args.remote_os,
        backend="dryrun" if args.dry_run else args.backend,
        char_delay=char_delay,
        key_dwell=key_dwell,
        shift_settle=shift_settle,
        symbol_delay=symbol_delay,
        key_step_delay=key_step_delay,
        clear_auto_indent=not args.no_clear_indent,
        eof_strip_autoclose=not args.no_strip_autoclose,
        countdown=args.countdown,
    )

    lines, warnings = prepare_text(raw_text)
    actions = build_actions(lines, config)
    est = estimate_duration(actions, key_dwell=config.key_dwell)

    print(f"File: {path.name} | {len(lines)} line(s), {sum(len(l) for l in lines)} char(s)")
    print(
        f"Settings: mode={config.mode}, remote_os={config.remote_os}, "
        f"wpm={args.wpm:.0f}, strip_autoclose={config.eof_strip_autoclose}, "
        f"countdown={config.countdown}s | Est. typing time: ~{est:.1f}s"
    )
    for w in warnings:
        print(f"Warning: {w}", file=sys.stderr)

    print("\n--- PREVIEW ---")
    for i, line in enumerate(lines, start=1):
        print(f"{i:4d} | {line}")
    print("---------------\n")

    if args.dry_run:
        return 0

    if not args.yes:
        try:
            input(
                f"Press Enter to confirm and start {config.countdown}s countdown "
                "(Ctrl+C to cancel)..."
            )
        except KeyboardInterrupt:
            print("\nCancelled.")
            return 1

    try:
        session = TypingSession(config, on_log=lambda m: print(m, flush=True))
        ok = session.run_actions(actions, enable_hotkeys=True)
        return 0 if ok else 1
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

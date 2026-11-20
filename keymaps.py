"""
US-ANSI macOS Quartz virtual keycode mappings (Carbon HIToolbox kVK_* constants).

Sending explicit virtual keycodes + modifier flags (instead of Unicode string
events) ensures Remote Desktop clients (Microsoft Windows App / RDP, AnyDesk,
TeamViewer, RustDesk, Parsec, VNC) accurately translate keystrokes into remote
hardware scancodes.
"""

from __future__ import annotations

from typing import Dict, Tuple

# Special / modifier virtual keycodes on macOS (HIToolbox Events.h)
SPECIAL_KEYCODES: Dict[str, int] = {
    "enter": 0x24,      # kVK_Return
    "return": 0x24,     # kVK_Return
    "tab": 0x30,        # kVK_Tab
    "space": 0x31,      # kVK_Space
    "backspace": 0x33,  # kVK_Delete (backspace)
    "esc": 0x35,        # kVK_Escape
    "cmd": 0x37,        # kVK_Command
    "shift": 0x38,      # kVK_Shift
    "option": 0x3A,     # kVK_Option
    "ctrl": 0x3B,       # kVK_Control
    "home": 0x73,       # kVK_Home
    "delete": 0x75,     # kVK_ForwardDelete
    "end": 0x77,        # kVK_End
    "left": 0x7B,       # kVK_LeftArrow
    "right": 0x7C,      # kVK_RightArrow
    "down": 0x7D,       # kVK_DownArrow
    "up": 0x7E,         # kVK_UpArrow
}

# Printable US-ANSI ASCII characters -> (virtual_keycode, needs_shift)
# Covers all 95 printable ASCII characters (0x20 through 0x7E).
_BASE_KEYCODES: Dict[str, int] = {
    "a": 0x00,
    "s": 0x01,
    "d": 0x02,
    "f": 0x03,
    "h": 0x04,
    "g": 0x05,
    "z": 0x06,
    "x": 0x07,
    "c": 0x08,
    "v": 0x09,
    "b": 0x0B,
    "q": 0x0C,
    "w": 0x0D,
    "e": 0x0E,
    "r": 0x0F,
    "y": 0x10,
    "t": 0x11,
    "1": 0x12,
    "2": 0x13,
    "3": 0x14,
    "4": 0x15,
    "6": 0x16,
    "5": 0x17,
    "=": 0x18,
    "9": 0x19,
    "7": 0x1A,
    "-": 0x1B,
    "8": 0x1C,
    "0": 0x1D,
    "]": 0x1E,
    "o": 0x1F,
    "u": 0x20,
    "[": 0x21,
    "i": 0x22,
    "p": 0x23,
    "l": 0x25,
    "j": 0x26,
    "'": 0x27,
    "k": 0x28,
    ";": 0x29,
    "\\": 0x2A,
    ",": 0x2B,
    "/": 0x2C,
    "n": 0x2D,
    "m": 0x2E,
    ".": 0x2F,
    " ": 0x31,
    "`": 0x32,
}

_SHIFTED_PAIRS: Dict[str, str] = {
    "!": "1",
    "@": "2",
    "#": "3",
    "$": "4",
    "%": "5",
    "^": "6",
    "&": "7",
    "*": "8",
    "(": "9",
    ")": "0",
    "_": "-",
    "+": "=",
    "{": "[",
    "}": "]",
    "|": "\\",
    ":": ";",
    '"': "'",
    "<": ",",
    ">": ".",
    "?": "/",
    "~": "`",
}

US_ANSI_CHAR_MAP: Dict[str, Tuple[int, bool]] = {}
for _ch, _code in _BASE_KEYCODES.items():
    US_ANSI_CHAR_MAP[_ch] = (_code, False)
    if "a" <= _ch <= "z":
        US_ANSI_CHAR_MAP[_ch.upper()] = (_code, True)

for _shifted, _base in _SHIFTED_PAIRS.items():
    US_ANSI_CHAR_MAP[_shifted] = (_BASE_KEYCODES[_base], True)

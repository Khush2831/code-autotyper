"""
Cross-platform OS keystroke injection backends (macOS, Windows, Linux).

- QuartzBackend (macOS default): Hardware-style macOS Quartz CGEvent virtual
  keycodes + kCGEventFlagsChanged modifier events (with device modifier masks)
  and Unicode metadata for maximum RDP/VNC/local reliability.
- Win32Backend (Windows default, zero external deps): Native Windows SendInput
  via stdlib ctypes using hardware scan codes (KEYEVENTF_SCANCODE) and
  KEYEVENTF_EXTENDEDKEY for navigation keys.
- PynputBackend (Linux default / universal fallback): Cross-platform pynput
  controller.
- DryRunBackend: In-memory recorder for testing and dry runs.
"""

from __future__ import annotations

import platform
import threading
import time
from typing import Callable, List, Optional, Protocol, Tuple

from keymaps import SPECIAL_KEYCODES, US_ANSI_CHAR_MAP


class AccessibilityPermissionError(RuntimeError):
    """Raised when macOS Accessibility permission is missing."""


class KeyBackend(Protocol):
    name: str

    def type_char(self, char: str, dwell_s: float, shift_settle_s: float) -> None: ...
    def press_key(self, key_name: str, dwell_s: float) -> None: ...
    def press_combo(self, key_names: Tuple[str, ...], dwell_s: float, mod_settle_s: float) -> None: ...


# macOS IOKit device-dependent left modifier masks (IOLLEvent.h).
_DEVICE_MOD_MASKS = {
    "ctrl": 0x00000001,    # NX_DEVICELCTLKEYMASK
    "shift": 0x00000002,   # NX_DEVICELSHIFTKEYMASK
    "cmd": 0x00000008,     # NX_DEVICELCMDKEYMASK
    "option": 0x00000020,  # NX_DEVICELALTKEYMASK
}


def check_macos_accessibility() -> Optional[bool]:
    """Return True/False on macOS for AXIsProcessTrusted(), or None on other OSes."""
    if platform.system() != "Darwin":
        return None
    try:
        import ApplicationServices  # type: ignore

        return bool(ApplicationServices.AXIsProcessTrusted())
    except ImportError:
        return None


class QuartzBackend:
    """macOS Quartz CGEvent backend using US-ANSI virtual keycodes + FlagsChanged."""

    name = "quartz"

    def __init__(self) -> None:
        try:
            import Quartz  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "Quartz (PyObjC) is unavailable. Install pyobjc-framework-Quartz or use --backend pynput."
            ) from exc

        trusted = check_macos_accessibility()
        if trusted is False:
            raise AccessibilityPermissionError(
                "macOS Accessibility permission is NOT granted for this process. "
                "Enable it in System Settings -> Privacy & Security -> Accessibility "
                "for your terminal/host app, then restart and retry."
            )

        self._q = Quartz
        self._source = Quartz.CGEventSourceCreate(
            Quartz.kCGEventSourceStateHIDSystemState
        )
        self._mod_flags = {
            "shift": Quartz.kCGEventFlagMaskShift | _DEVICE_MOD_MASKS["shift"],
            "cmd": Quartz.kCGEventFlagMaskCommand | _DEVICE_MOD_MASKS["cmd"],
            "ctrl": Quartz.kCGEventFlagMaskControl | _DEVICE_MOD_MASKS["ctrl"],
            "option": Quartz.kCGEventFlagMaskAlternate | _DEVICE_MOD_MASKS["option"],
        }

    def _post_modifier(self, keycode: int, flags: int) -> None:
        event = self._q.CGEventCreateKeyboardEvent(self._source, keycode, bool(flags))
        self._q.CGEventSetType(event, self._q.kCGEventFlagsChanged)
        self._q.CGEventSetFlags(event, flags)
        self._q.CGEventPost(self._q.kCGHIDEventTap, event)

    def _post_key(
        self,
        keycode: int,
        key_down: bool,
        flags: int = 0,
        unicode_char: str = "",
    ) -> None:
        event = self._q.CGEventCreateKeyboardEvent(self._source, keycode, key_down)
        self._q.CGEventSetFlags(event, flags)
        if unicode_char:
            self._q.CGEventKeyboardSetUnicodeString(
                event, len(unicode_char), unicode_char
            )
        self._q.CGEventPost(self._q.kCGHIDEventTap, event)

    def _post_unicode_fallback(self, char: str, dwell_s: float) -> None:
        self._post_key(0, True, 0, unicode_char=char)
        time.sleep(dwell_s)
        self._post_key(0, False, 0, unicode_char=char)

    def type_char(self, char: str, dwell_s: float, shift_settle_s: float) -> None:
        mapping = US_ANSI_CHAR_MAP.get(char)
        if mapping is None:
            self._post_unicode_fallback(char, dwell_s)
            return

        keycode, needs_shift = mapping
        if needs_shift:
            shift_code = SPECIAL_KEYCODES["shift"]
            shift_flag = self._mod_flags["shift"]
            time.sleep(min(0.012, shift_settle_s * 0.5))
            self._post_modifier(shift_code, shift_flag)
            time.sleep(shift_settle_s)
            try:
                self._post_key(keycode, True, shift_flag, unicode_char=char)
                time.sleep(dwell_s)
                self._post_key(keycode, False, shift_flag, unicode_char=char)
            finally:
                time.sleep(shift_settle_s)
                self._post_modifier(shift_code, 0)
        else:
            self._post_key(keycode, True, 0, unicode_char=char)
            time.sleep(dwell_s)
            self._post_key(keycode, False, 0, unicode_char=char)

    def press_key(self, key_name: str, dwell_s: float) -> None:
        keycode = SPECIAL_KEYCODES[key_name]
        self._post_key(keycode, True, 0)
        time.sleep(dwell_s)
        self._post_key(keycode, False, 0)

    def press_combo(
        self,
        key_names: Tuple[str, ...],
        dwell_s: float,
        mod_settle_s: float,
    ) -> None:
        mod_names = key_names[:-1]
        final_name = key_names[-1]
        final_code = SPECIAL_KEYCODES[final_name]

        active_flags = 0
        pressed_mods: List[Tuple[int, int]] = []
        try:
            for name in mod_names:
                code = SPECIAL_KEYCODES[name]
                flag = self._mod_flags.get(name, 0)
                active_flags |= flag
                self._post_modifier(code, active_flags)
                pressed_mods.append((code, flag))
                time.sleep(mod_settle_s)

            self._post_key(final_code, True, active_flags)
            time.sleep(dwell_s)
            self._post_key(final_code, False, active_flags)
        finally:
            for code, flag in reversed(pressed_mods):
                time.sleep(mod_settle_s)
                active_flags &= ~flag
                self._post_modifier(code, active_flags)


class Win32Backend:
    """
    Native Windows SendInput backend via stdlib ctypes (zero pip dependencies).
    Uses hardware scan codes so local apps and RDP/VNC clients handle every key cleanly.
    """

    name = "win32"

    _VK_MAP = {
        "backspace": (0x08, False),
        "tab": (0x09, False),
        "enter": (0x0D, False),
        "return": (0x0D, False),
        "shift": (0xA0, False),    # VK_LSHIFT
        "ctrl": (0xA2, False),     # VK_LCONTROL
        "option": (0xA4, False),   # VK_LMENU (Alt)
        "cmd": (0x5B, True),       # VK_LWIN
        "esc": (0x1B, False),
        "space": (0x20, False),
        "end": (0x23, True),
        "home": (0x24, True),
        "left": (0x25, True),
        "up": (0x26, True),
        "right": (0x27, True),
        "down": (0x28, True),
        "delete": (0x2E, True),
    }

    def __init__(self) -> None:
        if platform.system() != "Windows":
            raise RuntimeError("Win32Backend is only available on Windows.")

        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)

        ulong_ptr = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ulong_ptr),
            ]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ulong_ptr),
            ]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [
                ("uMsg", wintypes.DWORD),
                ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD),
            ]

        class INPUT_UNION(ctypes.Union):
            _fields_ = [
                ("mi", MOUSEINPUT),
                ("ki", KEYBDINPUT),
                ("hi", HARDWAREINPUT),
            ]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", INPUT_UNION)]

        self._INPUT = INPUT
        self._KEYBDINPUT = KEYBDINPUT
        self._INPUT_KEYBOARD = 1
        self._KEYEVENTF_EXTENDEDKEY = 0x0001
        self._KEYEVENTF_KEYUP = 0x0002
        self._KEYEVENTF_UNICODE = 0x0004
        self._KEYEVENTF_SCANCODE = 0x0008

    def _send_vk(self, vk: int, key_down: bool, extended: bool = False) -> None:
        scan = self._user32.MapVirtualKeyW(vk, 0)
        flags = self._KEYEVENTF_SCANCODE
        if extended:
            flags |= self._KEYEVENTF_EXTENDEDKEY
        if not key_down:
            flags |= self._KEYEVENTF_KEYUP
        inp = self._INPUT(
            type=self._INPUT_KEYBOARD,
            ki=self._KEYBDINPUT(wVk=0, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0),
        )
        self._user32.SendInput(1, self._ctypes.byref(inp), self._ctypes.sizeof(self._INPUT))

    def _send_unicode(self, char: str, dwell_s: float) -> None:
        code = ord(char)
        down = self._INPUT(
            type=self._INPUT_KEYBOARD,
            ki=self._KEYBDINPUT(wVk=0, wScan=code, dwFlags=self._KEYEVENTF_UNICODE, time=0, dwExtraInfo=0),
        )
        up = self._INPUT(
            type=self._INPUT_KEYBOARD,
            ki=self._KEYBDINPUT(
                wVk=0,
                wScan=code,
                dwFlags=self._KEYEVENTF_UNICODE | self._KEYEVENTF_KEYUP,
                time=0,
                dwExtraInfo=0,
            ),
        )
        self._user32.SendInput(1, self._ctypes.byref(down), self._ctypes.sizeof(self._INPUT))
        time.sleep(dwell_s)
        self._user32.SendInput(1, self._ctypes.byref(up), self._ctypes.sizeof(self._INPUT))

    def type_char(self, char: str, dwell_s: float, shift_settle_s: float) -> None:
        vk_result = self._user32.VkKeyScanW(ord(char))
        if vk_result == -1:
            self._send_unicode(char, dwell_s)
            return

        vk = vk_result & 0xFF
        shift_state = (vk_result >> 8) & 0xFF
        needs_shift = bool(shift_state & 1)
        needs_ctrl = bool(shift_state & 2)
        needs_alt = bool(shift_state & 4)

        mods: List[int] = []
        if needs_shift:
            mods.append(0xA0)  # VK_LSHIFT
        if needs_ctrl:
            mods.append(0xA2)  # VK_LCONTROL
        if needs_alt:
            mods.append(0xA4)  # VK_LMENU

        if mods:
            time.sleep(min(0.010, shift_settle_s * 0.5))
            for m in mods:
                self._send_vk(m, True)
                time.sleep(shift_settle_s)
        try:
            self._send_vk(vk, True)
            time.sleep(dwell_s)
            self._send_vk(vk, False)
        finally:
            for m in reversed(mods):
                time.sleep(shift_settle_s)
                self._send_vk(m, False)

    def press_key(self, key_name: str, dwell_s: float) -> None:
        vk, ext = self._VK_MAP[key_name]
        self._send_vk(vk, True, extended=ext)
        time.sleep(dwell_s)
        self._send_vk(vk, False, extended=ext)

    def press_combo(
        self,
        key_names: Tuple[str, ...],
        dwell_s: float,
        mod_settle_s: float,
    ) -> None:
        mods = [self._VK_MAP[n] for n in key_names[:-1]]
        final_vk, final_ext = self._VK_MAP[key_names[-1]]

        for vk, ext in mods:
            self._send_vk(vk, True, extended=ext)
            time.sleep(mod_settle_s)
        try:
            self._send_vk(final_vk, True, extended=final_ext)
            time.sleep(dwell_s)
            self._send_vk(final_vk, False, extended=final_ext)
        finally:
            for vk, ext in reversed(mods):
                time.sleep(mod_settle_s)
                self._send_vk(vk, False, extended=ext)


class PynputBackend:
    """Cross-platform pynput keyboard controller backend (default on Linux)."""

    name = "pynput"

    def __init__(self) -> None:
        try:
            from pynput import keyboard
        except ImportError as exc:
            raise RuntimeError(
                "pynput is required for this backend. Install it with: pip3 install pynput"
            ) from exc

        self._controller = keyboard.Controller()
        self._key_map = {
            "enter": keyboard.Key.enter,
            "return": keyboard.Key.enter,
            "esc": keyboard.Key.esc,
            "backspace": keyboard.Key.backspace,
            "delete": keyboard.Key.delete,
            "tab": keyboard.Key.tab,
            "space": keyboard.Key.space,
            "home": keyboard.Key.home,
            "end": keyboard.Key.end,
            "left": keyboard.Key.left,
            "right": keyboard.Key.right,
            "up": keyboard.Key.up,
            "down": keyboard.Key.down,
            "shift": keyboard.Key.shift,
            "ctrl": keyboard.Key.ctrl,
            "cmd": keyboard.Key.cmd,
            "option": keyboard.Key.alt,
        }

    def type_char(self, char: str, dwell_s: float, shift_settle_s: float) -> None:
        self._controller.type(char)
        if dwell_s > 0:
            time.sleep(dwell_s * 0.25)

    def press_key(self, key_name: str, dwell_s: float) -> None:
        key_obj = self._key_map[key_name]
        self._controller.press(key_obj)
        time.sleep(dwell_s)
        self._controller.release(key_obj)

    def press_combo(
        self,
        key_names: Tuple[str, ...],
        dwell_s: float,
        mod_settle_s: float,
    ) -> None:
        keys = [self._key_map[name] for name in key_names]
        modifiers = keys[:-1]
        final_key = keys[-1]

        for mod in modifiers:
            self._controller.press(mod)
            time.sleep(mod_settle_s)
        try:
            self._controller.press(final_key)
            time.sleep(dwell_s)
            self._controller.release(final_key)
        finally:
            for mod in reversed(modifiers):
                time.sleep(mod_settle_s)
                self._controller.release(mod)


class DryRunBackend:
    """In-memory backend for unit tests and dry runs."""

    name = "dryrun"

    def __init__(self) -> None:
        self.events: List[Tuple[str, object]] = []

    def type_char(self, char: str, dwell_s: float, shift_settle_s: float) -> None:
        self.events.append(("char", char))

    def press_key(self, key_name: str, dwell_s: float) -> None:
        self.events.append(("key", key_name))

    def press_combo(
        self,
        key_names: Tuple[str, ...],
        dwell_s: float,
        mod_settle_s: float,
    ) -> None:
        self.events.append(("combo", key_names))


class HotkeyHandle:
    """Uniform stop handle returned by start_hotkey_listener()."""

    def __init__(self, stop_fn: Callable[[], None]) -> None:
        self._stop_fn = stop_fn

    def stop(self) -> None:
        try:
            self._stop_fn()
        except Exception:
            pass


def start_hotkey_listener(
    on_toggle_pause: Callable[[], None],
    on_stop: Callable[[], None],
) -> Optional[HotkeyHandle]:
    """
    Start a global F8 (Pause/Resume) and F9 (Stop) listener across macOS/Windows/Linux.
    Uses pynput when available, or native Win32 GetAsyncKeyState polling on Windows.
    """
    try:
        from pynput import keyboard

        def _on_press(key: object) -> Optional[bool]:
            if key == keyboard.Key.f8:
                on_toggle_pause()
            elif key == keyboard.Key.f9:
                on_stop()
                return False
            return None

        listener = keyboard.Listener(on_press=_on_press)
        listener.start()
        return HotkeyHandle(listener.stop)
    except Exception:
        pass

    if platform.system() == "Windows":
        try:
            import ctypes

            user32 = ctypes.WinDLL("user32")
            stop_evt = threading.Event()
            vk_f8, vk_f9 = 0x77, 0x78

            def _poll() -> None:
                prev_f8 = False
                while not stop_evt.is_set():
                    f9_down = bool(user32.GetAsyncKeyState(vk_f9) & 0x8000)
                    if f9_down:
                        on_stop()
                        return
                    f8_down = bool(user32.GetAsyncKeyState(vk_f8) & 0x8000)
                    if f8_down and not prev_f8:
                        on_toggle_pause()
                    prev_f8 = f8_down
                    time.sleep(0.05)

            t = threading.Thread(target=_poll, daemon=True)
            t.start()
            return HotkeyHandle(stop_evt.set)
        except Exception:
            return None

    return None


def get_available_backends() -> List[str]:
    """Return backend names supported on the current machine."""
    system = platform.system()
    available = ["auto"]
    if system == "Darwin":
        try:
            import Quartz  # noqa: F401
            available.append("quartz")
        except ImportError:
            pass
    elif system == "Windows":
        available.append("win32")

    try:
        import pynput  # noqa: F401
        available.append("pynput")
    except ImportError:
        pass
    return available


def create_backend(name: str = "auto") -> KeyBackend:
    """Instantiate a keystroke backend ('auto', 'quartz', 'win32', 'pynput', 'dryrun')."""
    if name == "dryrun":
        return DryRunBackend()
    if name == "pynput":
        return PynputBackend()
    if name == "quartz":
        return QuartzBackend()
    if name == "win32":
        return Win32Backend()
    if name == "auto":
        system = platform.system()
        if system == "Darwin":
            try:
                return QuartzBackend()
            except AccessibilityPermissionError:
                raise
            except RuntimeError:
                return PynputBackend()
        if system == "Windows":
            return Win32Backend()
        return PynputBackend()
    raise ValueError(f"Unknown backend: {name}")

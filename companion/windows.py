import ctypes as ct
from ctypes import wintypes as wt

from PySide6.QtCore import QAbstractNativeEventFilter, QRect, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence

user = ct.windll.user32
user.GetForegroundWindow.restype = wt.HWND
user.GetClientRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
user.ClientToScreen.argtypes = [wt.HWND, ct.POINTER(wt.POINT)]
user.WindowFromPoint.argtypes = [wt.POINT]
user.WindowFromPoint.restype = wt.HWND
user.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
user.IsWindowVisible.argtypes = [wt.HWND]
user.IsIconic.argtypes = [wt.HWND]
user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
user.ShowWindowAsync.argtypes = [wt.HWND, ct.c_int]
callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def owns(handle, pid):
    if not handle or not pid:
        return False
    actual = wt.DWORD()
    user.GetWindowThreadProcessId(handle, ct.byref(actual))
    return actual.value == pid


def find_game(pid=None):
    found = []
    foreground = user.GetForegroundWindow()

    @callback
    def check(hwnd, param):
        if user.IsWindowVisible(hwnd) and (pid is None or owns(hwnd, pid)):
            title = ct.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            if title.value.strip().casefold() in (
                "starcraft ii",
                "starcraft ii: legacy of the void",
                "starcraft 2",
            ):
                found.append(hwnd)
                if hwnd == foreground:
                    return False
        return True

    if foreground and not check(foreground, 0):
        return foreground
    user.EnumWindows(check, 0)
    return (
        foreground
        if foreground in found
        else next((h for h in found if not user.IsIconic(h)), found[0] if found else None)
    )


def client_geometry(client, screens):
    # Windows leaves monitor origins in native pixels. Convert only offsets
    # within the display that contains the largest visible part of the client.
    best = None
    area = 0
    for screen in screens:
        g = screen.geometry()
        d = screen.devicePixelRatio()
        native = QRect(g.x(), g.y(), round(g.width() * d), round(g.height() * d))
        visible = client.intersected(native)
        if visible.isEmpty() or visible.width() * visible.height() <= area:
            continue
        area = visible.width() * visible.height()
        best = QRect(
            g.x() + round((visible.x() - g.x()) / d),
            g.y() + round((visible.y() - g.y()) / d),
            round(visible.width() / d),
            round(visible.height() / d),
        ).intersected(g)
    return best if best and best.width() >= 100 and best.height() >= 60 else None


def bounds(hwnd, monitor):
    screens = QGuiApplication.screens()
    selected = next((s for s in screens if s.name() == monitor), None)
    if hwnd:
        if (
            not user.IsWindowVisible(hwnd)
            or user.IsIconic(hwnd)
            or hwnd != user.GetForegroundWindow()
        ):
            return None
        if not selected:
            rect = wt.RECT()
            point = wt.POINT()
            if not user.GetClientRect(hwnd, ct.byref(rect)) or not user.ClientToScreen(
                hwnd, ct.byref(point)
            ):
                return None
            return client_geometry(QRect(point.x, point.y, rect.right, rect.bottom), screens)
    display = selected or QGuiApplication.primaryScreen()
    return display.geometry() if display else None


def combination(text):
    seq = QKeySequence(text)
    if seq.count() != 1:
        raise ValueError("Choose one key combination per action.")
    combo = seq[0]
    mod = combo.keyboardModifiers()
    flags = sum(
        bit
        for key, bit in [
            (Qt.KeyboardModifier.AltModifier, 1),
            (Qt.KeyboardModifier.ControlModifier, 2),
            (Qt.KeyboardModifier.ShiftModifier, 4),
            (Qt.KeyboardModifier.MetaModifier, 8),
        ]
        if mod & key
    )
    k = int(combo.key())
    if Qt.Key.Key_F1 <= k <= Qt.Key.Key_F24:
        k = k - int(Qt.Key.Key_F1) + 112
    elif not (48 <= k <= 57 or 65 <= k <= 90):
        raise ValueError("Use a function key, digit or letter.")
    elif not flags:
        raise ValueError("Add a modifier to letters or digits.")
    return flags | 0x4000, k


class Hotkeys(QAbstractNativeEventFilter):
    def __init__(self, control):
        super().__init__()
        self.control = control
        self.registered = []
        QGuiApplication.instance().installNativeEventFilter(self)

    def clear(self):
        for i in self.registered:
            user.UnregisterHotKey(None, i)
        self.registered.clear()

    def restore(self, settings):
        # A previous custom binding might already use the new default combination.
        try:
            self.apply(settings.shortcuts)
        except ValueError:
            if not self.registered:
                self.apply(settings.keys)
            raise

    def apply(self, keys):
        combos = [combination(t) for t in keys]
        if len(combos) not in (3, 4) or len(set(combos)) != len(combos):
            raise ValueError("Choose different shortcuts.")
        self.clear()
        failed = []
        for i, (flags, k) in enumerate(combos, 1):
            if user.RegisterHotKey(None, i, flags, k):
                self.registered.append(i)
            else:
                failed.append(keys[i - 1])
        if failed:
            raise ValueError("Shortcut in use · " + ", ".join(failed))

    def nativeEventFilter(self, kind, message):
        msg = wt.MSG.from_address(int(message))
        if msg.message == 0x312 and msg.wParam in self.registered:
            self.control(("toggle", "reset", "visibility", "companion")[msg.wParam - 1])
            return True, 0
        return False, 0

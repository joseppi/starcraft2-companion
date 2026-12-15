"""Advertise a private game across Companion profiles in this Windows session."""

import ctypes
from contextlib import contextmanager
from ctypes import wintypes as wt

NAME = r"Local\SC2Companion.Play"
ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
_kernel.CreateMutexW.restype = wt.HANDLE
_kernel.OpenMutexW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
_kernel.OpenMutexW.restype = wt.HANDLE
_kernel.CloseHandle.argtypes = [wt.HANDLE]


@contextmanager
def claim():
    # Only the handle's lifetime matters. Windows closes it on process exit,
    # so a crash cannot leave a permanent flag in any profile.
    handle = _kernel.CreateMutexW(None, False, NAME)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            raise RuntimeError("Another Companion window is already starting practice.")
        yield
    finally:
        _kernel.CloseHandle(handle)


def active():
    handle = _kernel.OpenMutexW(SYNCHRONIZE, False, NAME)
    if not handle:
        return False
    _kernel.CloseHandle(handle)
    return True

"""Single-instance mutex. No heavy imports — __main__ checks this before
loading numpy/sounddevice/whisper, so a duplicate launch exits instantly."""

import ctypes

NAME = "flujo-single-instance"
_state = {"k32": None, "handle": None}


def acquire() -> bool:
    """True if this process now owns the instance lock."""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.CreateMutexW(None, False, NAME)
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            if handle:
                k32.CloseHandle(handle)
            return False
        _state.update(k32=k32, handle=handle)
        return True
    except Exception:
        return True  # fail open (non-Windows / dev environments)


def release():
    """Hand the lock back early — used by the panel's Restart."""
    if _state["k32"] and _state["handle"]:
        try:
            _state["k32"].CloseHandle(_state["handle"])
        except Exception:
            pass
        _state.update(k32=None, handle=None)

"""Small Windows-only helpers."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_NAMES = {"flightsimulator2024.exe"}


def msfs_process_running() -> bool:
    """Return True when the MSFS 2024 process is present.

    The SimConnect package blocks for a few seconds trying to connect when the
    simulator is absent.  Checking for the process first keeps the adapter's
    background loop responsive before the user starts the sim.
    """
    if sys.platform != "win32":
        return False
    try:
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        enum_processes = psapi.EnumProcesses
        enum_processes.argtypes = [ctypes.POINTER(wt.DWORD), wt.DWORD, ctypes.POINTER(wt.DWORD)]
        enum_processes.restype = wt.BOOL
        open_process = kernel32.OpenProcess
        open_process.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        open_process.restype = wt.HANDLE
        query_name = kernel32.QueryFullProcessImageNameW
        query_name.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
        query_name.restype = wt.BOOL
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [wt.HANDLE]
        close_handle.restype = wt.BOOL

        capacity = 4096
        pids = (wt.DWORD * capacity)()
        needed = wt.DWORD()
        if not enum_processes(pids, ctypes.sizeof(pids), ctypes.byref(needed)):
            return False
        count = min(capacity, int(needed.value) // ctypes.sizeof(wt.DWORD))
        for i in range(count):
            pid = int(pids[i])
            if pid == 0:
                continue
            handle = open_process(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                continue
            try:
                buffer = ctypes.create_unicode_buffer(1024)
                size = wt.DWORD(len(buffer))
                if query_name(handle, 0, buffer, ctypes.byref(size)):
                    name = buffer.value.replace("\x00", "").rsplit("\\", 1)[-1].lower()
                    if name in _PROCESS_NAMES:
                        return True
            finally:
                close_handle(handle)
        return False
    except Exception:
        # Fail open only if the API is unavailable; the caller can still try
        # SimConnect and report its own error.
        return True

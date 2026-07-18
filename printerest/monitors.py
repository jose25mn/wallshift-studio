from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass


@dataclass(frozen=True)
class DisplayMonitor:
    id: str
    name: str
    left: int
    top: int
    width: int
    height: int
    primary: bool


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


MONITORINFOF_PRIMARY = 1


def detect_monitors() -> list[DisplayMonitor]:
    _enable_dpi_awareness()
    user32 = ctypes.windll.user32
    monitors: list[DisplayMonitor] = []

    monitor_enum_proc = ctypes.WINFUNCTYPE(
        ctypes.c_int,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(RECT),
        wintypes.LPARAM,
    )

    def callback(
        monitor_handle: wintypes.HMONITOR,
        _device_context: wintypes.HDC,
        _rect: ctypes.POINTER(RECT),
        _data: wintypes.LPARAM,
    ) -> int:
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not user32.GetMonitorInfoW(monitor_handle, ctypes.byref(info)):
            return 1

        width = info.rcMonitor.right - info.rcMonitor.left
        height = info.rcMonitor.bottom - info.rcMonitor.top
        index = len(monitors) + 1
        monitors.append(
            DisplayMonitor(
                id=info.szDevice or f"monitor-{index}",
                name=f"Monitor {index}",
                left=info.rcMonitor.left,
                top=info.rcMonitor.top,
                width=width,
                height=height,
                primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
            )
        )
        return 1

    if not user32.EnumDisplayMonitors(0, 0, monitor_enum_proc(callback), 0):
        raise RuntimeError("Could not enumerate Windows monitors.")

    return monitors


def _enable_dpi_awareness() -> None:
    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass

    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def virtual_bounds(monitors: list[DisplayMonitor]) -> tuple[int, int, int, int]:
    if not monitors:
        raise ValueError("No monitors detected.")

    left = min(monitor.left for monitor in monitors)
    top = min(monitor.top for monitor in monitors)
    right = max(monitor.left + monitor.width for monitor in monitors)
    bottom = max(monitor.top + monitor.height for monitor in monitors)
    return left, top, right - left, bottom - top

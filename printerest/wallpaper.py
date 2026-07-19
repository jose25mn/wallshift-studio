from __future__ import annotations

import ctypes
import winreg
from pathlib import Path
from uuid import UUID

from .monitors import DisplayMonitor, RECT


SPI_SETDESKWALLPAPER = 20
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDWININICHANGE = 0x02


def apply_wallpaper(path: Path) -> None:
    resolved = path.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Wallpaper not found: {resolved}")

    _set_span_style()
    result = ctypes.windll.user32.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER,
        0,
        str(resolved),
        SPIF_UPDATEINIFILE | SPIF_SENDWININICHANGE,
    )
    if not result:
        raise RuntimeError("Windows refused to apply the wallpaper.")


def apply_wallpapers_to_monitors(wallpapers: list[tuple[DisplayMonitor, Path]]) -> None:
    if not wallpapers:
        raise ValueError("No monitor wallpapers to apply.")

    desktop = _create_desktop_wallpaper()
    try:
        monitor_paths = _desktop_wallpaper_monitor_paths(desktop)
        for monitor, path in wallpapers:
            resolved = path.resolve()
            if not resolved.exists():
                raise FileNotFoundError(f"Wallpaper not found: {resolved}")
            device_path = _match_desktop_wallpaper_monitor(desktop, monitor_paths, monitor)
            _desktop_wallpaper_set(desktop, device_path, resolved)
    finally:
        _desktop_wallpaper_release(desktop)


def _set_span_style() -> None:
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Control Panel\Desktop",
        0,
        winreg.KEY_SET_VALUE,
    ) as key:
        winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, "22")
        winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, "0")


def _set_fill_style() -> None:
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Control Panel\Desktop",
        0,
        winreg.KEY_SET_VALUE,
    ) as key:
        winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, "10")
        winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, "0")


def _create_desktop_wallpaper() -> ctypes.c_void_p:
    try:
        ctypes.oledll.ole32.CoInitialize(None)
    except OSError:
        pass
    clsid = _guid("C2CF3110-460E-4fc1-B9D0-8A1C0C9CC4BD")
    iid = _guid("B92B56A9-8B55-4E14-9A89-0199BBB6F93B")
    instance = ctypes.c_void_p()
    result = ctypes.oledll.ole32.CoCreateInstance(
        ctypes.byref(clsid),
        None,
        23,
        ctypes.byref(iid),
        ctypes.byref(instance),
    )
    if result != 0:
        raise RuntimeError(f"Could not create IDesktopWallpaper: HRESULT 0x{result & 0xffffffff:08x}")
    _set_fill_style()
    return instance


def _desktop_wallpaper_monitor_paths(desktop: ctypes.c_void_p) -> list[str]:
    count = ctypes.c_uint()
    _call(desktop, 6, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint))(desktop, ctypes.byref(count))
    paths: list[str] = []
    for index in range(count.value):
        raw_path = ctypes.c_wchar_p()
        _call(desktop, 5, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_wchar_p))(
            desktop,
            index,
            ctypes.byref(raw_path),
        )
        paths.append(raw_path.value or "")
        ctypes.oledll.ole32.CoTaskMemFree(raw_path)
    return paths


def _match_desktop_wallpaper_monitor(
    desktop: ctypes.c_void_p,
    monitor_paths: list[str],
    monitor: DisplayMonitor,
) -> str:
    for device_path in monitor_paths:
        rect = RECT()
        _call(desktop, 7, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.POINTER(RECT))(
            desktop,
            device_path,
            ctypes.byref(rect),
        )
        if (
            rect.left == monitor.left
            and rect.top == monitor.top
            and rect.right - rect.left == monitor.width
            and rect.bottom - rect.top == monitor.height
        ):
            return device_path
    raise RuntimeError(f"Could not match Windows wallpaper monitor for {monitor.id}.")


def _desktop_wallpaper_set(desktop: ctypes.c_void_p, monitor_id: str, path: Path) -> None:
    _call(desktop, 3, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p)(
        desktop,
        monitor_id,
        str(path),
    )


def _desktop_wallpaper_release(desktop: ctypes.c_void_p) -> None:
    vtable = ctypes.cast(desktop, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
    release(desktop)


def _call(instance: ctypes.c_void_p, index: int, *argtypes):
    vtable = ctypes.cast(instance, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(ctypes.c_long, *argtypes)
    function = prototype(vtable[index])

    def checked(*args):
        result = function(*args)
        if result != 0:
            raise RuntimeError(f"IDesktopWallpaper call failed: HRESULT 0x{result & 0xffffffff:08x}")
        return result

    return checked


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(value: str) -> GUID:
    uuid = UUID(value)
    data4 = (ctypes.c_ubyte * 8).from_buffer_copy(uuid.bytes[8:])
    return GUID(uuid.time_low, uuid.time_mid, uuid.time_hi_version, data4)

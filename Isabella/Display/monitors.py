"""Windows monitors through DDC/CI, using only the system libraries."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
import re
import sys
from ctypes import wintypes


@dataclass(frozen=True)
class MonitorInfo:
    device: str
    name: str
    primary: bool = False


class MonitorUnavailable(RuntimeError):
    """The monitor did not accept the brightness command."""


class _MonitorInfoEx(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32),
    ]


class _PhysicalMonitor(ctypes.Structure):
    # The Windows header packs this structure to one byte.
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("handle", wintypes.HANDLE), ("description", wintypes.WCHAR * 128)]


class WindowsMonitors:
    """Every operation opens and closes its handles, so plugging a monitor in or out is safe."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise MonitorUnavailable("Monitor control requires Windows")
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)
        self._callback_type = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM,
        )
        self._declare()

    def _declare(self) -> None:
        dword_pointer = ctypes.POINTER(wintypes.DWORD)
        physical_pointer = ctypes.POINTER(_PhysicalMonitor)
        signatures = (
            (self._user32.EnumDisplayMonitors, [wintypes.HDC, ctypes.POINTER(wintypes.RECT), self._callback_type, wintypes.LPARAM]),
            (self._user32.GetMonitorInfoW, [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfoEx)]),
            (self._dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR, [wintypes.HMONITOR, dword_pointer]),
            (self._dxva2.GetPhysicalMonitorsFromHMONITOR, [wintypes.HMONITOR, wintypes.DWORD, physical_pointer]),
            (self._dxva2.DestroyPhysicalMonitors, [wintypes.DWORD, physical_pointer]),
            (self._dxva2.GetMonitorBrightness, [wintypes.HANDLE, dword_pointer, dword_pointer, dword_pointer]),
            (self._dxva2.SetMonitorBrightness, [wintypes.HANDLE, wintypes.DWORD]),
        )
        for function, arguments in signatures:
            function.argtypes = arguments
            function.restype = wintypes.BOOL

    def _displays(self) -> list[tuple[int, _MonitorInfoEx]]:
        handles: list[int] = []

        def collect(handle, _context, _area, _data):
            handles.append(handle)
            return True

        callback = self._callback_type(collect)
        if not self._user32.EnumDisplayMonitors(None, None, callback, 0):
            raise MonitorUnavailable("Windows did not list the monitors")
        displays = []
        for handle in handles:
            info = _MonitorInfoEx()
            info.cbSize = ctypes.sizeof(info)
            if self._user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                displays.append((handle, info))
        return sorted(displays, key=lambda item: _device_number(item[1].szDevice))

    def list(self) -> list[MonitorInfo]:
        found = []
        for handle, info in self._displays():
            try:
                with self._physical(handle) as monitor:
                    name = monitor.description
            except MonitorUnavailable:
                name = ""
            found.append(MonitorInfo(info.szDevice, name or info.szDevice, bool(info.dwFlags & 1)))
        return found

    @contextmanager
    def _physical(self, handle: int):
        count = wintypes.DWORD()
        if not self._dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(handle, ctypes.byref(count)) or not count.value:
            raise MonitorUnavailable("No physical monitor behind this display")
        monitors = (_PhysicalMonitor * count.value)()
        if not self._dxva2.GetPhysicalMonitorsFromHMONITOR(handle, count, monitors):
            raise MonitorUnavailable("Windows did not open the monitor")
        try:
            yield monitors[0]
        finally:
            self._dxva2.DestroyPhysicalMonitors(count, monitors)

    @contextmanager
    def _open(self, device: str):
        handle = next((item for item, info in self._displays() if info.szDevice == device), None)
        if handle is None:
            raise MonitorUnavailable("The monitor is no longer connected")
        with self._physical(handle) as monitor:
            yield monitor.handle

    def _range(self, handle) -> tuple[int, int, int]:
        low, current, high = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
        if not self._dxva2.GetMonitorBrightness(handle, ctypes.byref(low), ctypes.byref(current), ctypes.byref(high)):
            raise MonitorUnavailable("The monitor does not report its brightness (DDC/CI)")
        if high.value <= low.value:
            raise MonitorUnavailable("The monitor reported an invalid brightness range")
        return low.value, current.value, high.value

    def get_brightness(self, device: str) -> int:
        with self._open(device) as handle:
            low, current, high = self._range(handle)
            return round((current - low) * 100 / (high - low))

    def set_brightness(self, device: str, percent: int) -> None:
        with self._open(device) as handle:
            low, _, high = self._range(handle)
            if not self._dxva2.SetMonitorBrightness(handle, low + round((high - low) * percent / 100)):
                raise MonitorUnavailable("The monitor refused the brightness change (DDC/CI)")


def _device_number(device: str) -> int:
    match = re.search(r"(\d+)$", device)
    return int(match.group(1)) if match else 0

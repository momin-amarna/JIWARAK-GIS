"""Windows commit and GPU performance counters."""

import ctypes as c
from ctypes import wintypes as w

from app.windows_telemetry import PdhValue

class PerformanceInformation(c.Structure):
    _fields_ = [("cb", w.DWORD)] + [(name, c.c_size_t) for name in (
        "commit_total", "commit_limit", "commit_peak", "physical_total", "physical_available",
        "system_cache", "kernel_total", "kernel_paged", "kernel_nonpaged", "page_size",
    )] + [(name, w.DWORD) for name in ("handles", "processes", "threads")]


class CounterItem(c.Structure):
    _fields_ = [("name", w.LPWSTR), ("reading", PdhValue)]


GPU_COUNTERS = {
    "adapter_dedicated_bytes": r"\GPU Adapter Memory(*)\Dedicated Usage",
    "adapter_shared_bytes": r"\GPU Adapter Memory(*)\Shared Usage",
    "process_dedicated_bytes": r"\GPU Process Memory(*)\Dedicated Usage",
    "process_shared_bytes": r"\GPU Process Memory(*)\Shared Usage",
    "pagefile_usage_percent": r"\Paging File(*)\% Usage",
}


def performance():
    info = PerformanceInformation()
    info.cb = c.sizeof(info)
    if not c.windll.psapi.GetPerformanceInfo(c.byref(info), info.cb):
        raise c.WinError()
    return {f"{name}_bytes": getattr(info, name) * info.page_size for name in
            ("commit_total", "commit_limit", "commit_peak", "physical_total", "physical_available")}


def series(sampler, handle):
    length, count = w.DWORD(), w.DWORD()
    read = sampler.pdh.PdhGetFormattedCounterArrayW
    read(handle, 0x200, c.byref(length), c.byref(count), None)
    if not length.value:
        return {}
    buffer = c.create_string_buffer(length.value)
    if read(handle, 0x200, c.byref(length), c.byref(count), buffer):
        return {}
    rows = c.cast(buffer, c.POINTER(CounterItem))
    return {rows[i].name: rows[i].reading.value for i in range(count.value)
            if rows[i].reading.status in (0, 1)}

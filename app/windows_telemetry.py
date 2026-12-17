"""Sample the normal Windows workload during local Ollama evaluation."""

import ctypes as c
import os
import shutil
import subprocess
import time
from ctypes import wintypes as w


class PdhValue(c.Structure):
    _fields_ = [("status", w.DWORD), ("value", c.c_double)]


class WindowsSampler:
    def __init__(self):
        self.kernel = c.windll.kernel32
        self.pdh = c.windll.pdh
        self.query = c.c_void_p()
        self.counters = {}
        self.previous_cpu = None
        self.nvidia = shutil.which("nvidia-smi.exe")
        self.errors = []
        if self.pdh.PdhOpenQueryW(None, 0, c.byref(self.query)) == 0:
            for field, path in (
                ("pages_in_per_s", r"\Memory\Pages Input/sec"),
                ("pages_out_per_s", r"\Memory\Pages Output/sec"),
                ("committed_percent", r"\Memory\% Committed Bytes In Use"),
            ):
                counter = c.c_void_p()
                if self.pdh.PdhAddEnglishCounterW(self.query, path, 0, c.byref(counter)) == 0:
                    self.counters[field] = counter
                else:
                    self.errors.append(field)
            self.pdh.PdhCollectQueryData(self.query)
        else:
            self.errors.append("PDH query")

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)

    def sample(self):
        sample = {"time": time.time(), "monotonic": time.monotonic()}
        memory = (c.c_ulonglong * 8)()
        memory[0] = c.sizeof(memory)
        if self.kernel.GlobalMemoryStatusEx(c.byref(memory)):
            sample["ram_total_mib"] = round(memory[1] / 2**20, 1)
            sample["ram_available_mib"] = round(memory[2] / 2**20, 1)
            # dwMemoryLoad occupies the high half of the first packed word.
            sample["memory_load_percent"] = memory[0] >> 32
        times = (c.c_ulonglong * 3)()
        if self.kernel.GetSystemTimes(*(c.byref(times, i * 8) for i in range(3))):
            if self.previous_cpu:
                idle, kernel, user = (current - previous for current, previous in zip(times, self.previous_cpu))
                if kernel + user:
                    sample["cpu_util_percent"] = round(100 * (kernel + user - idle) / (kernel + user), 1)
            self.previous_cpu = tuple(times)
        if self.query and self.pdh.PdhCollectQueryData(self.query) == 0:
            for field, counter in self.counters.items():
                value = PdhValue()
                result = self.pdh.PdhGetFormattedCounterValue(counter, 0x200, None, c.byref(value))
                if result == 0 and value.status in (0, 1):
                    sample[field] = round(value.value, 1)
        if self.nvidia:
            try:
                gpu = subprocess.run(
                    [self.nvidia, "--query-gpu=memory.total,memory.used,utilization.gpu",
                     "--format=csv,noheader,nounits", "-i", "0"],
                    capture_output=True, text=True, timeout=3, check=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                values = [int(field.strip()) for field in gpu.stdout.strip().split(",")]
                sample.update(zip(("vram_total_mib", "vram_used_mib", "gpu_util_percent"), values, strict=True))
            except (OSError, ValueError, subprocess.SubprocessError):
                sample["gpu_sample_error"] = True
        return sample


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Windows telemetry requires Windows")
    sampler = WindowsSampler()
    try:
        time.sleep(1)
        print(sampler.sample())
        print("Unavailable counters:", sampler.errors)
    finally:
        sampler.close()

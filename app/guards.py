"""Resource preflight and live monitor for a single local model process."""

import ctypes as c
import json
import os
import threading
import time

from app import ollama_client as v1
from app.counters import GPU_COUNTERS, performance, series
from app.windows_telemetry import WindowsSampler

GIB = 2**30


PORT = 11434


def memory():
    sample = performance()
    sample["time"] = time.time()
    sample["headroom_gib"] = (sample["commit_limit_bytes"] - sample["commit_total_bytes"]) / GIB
    sample["available_gib"] = sample["physical_available_bytes"] / GIB
    return sample


def write_row(handle, value):
    handle.write(json.dumps(value, ensure_ascii=False) + "\n")
    handle.flush()


def preflight(path, sample=memory):
    rows = []
    start = time.monotonic()
    with path.open("x", encoding="utf-8") as handle:
        while True:
            row = sample()
            row["elapsed_s"] = time.monotonic() - start
            rows.append(row)
            write_row(handle, row)
            if row["elapsed_s"] >= 15:
                break
            time.sleep(0.5)
    commit = min(row["headroom_gib"] for row in rows)
    physical = min(row["available_gib"] for row in rows)
    gap = max(right["elapsed_s"] - left["elapsed_s"] for left, right in zip(rows, rows[1:]))
    passed = commit >= 8.5 and physical >= 8 and gap <= 1.0
    print(f"Pre-load gate: min commit {commit:.4f} GiB; min physical {physical:.4f} GiB; "
          f"samples {len(rows)}, max gap {gap:.3f} s; pass {passed}", flush=True)
    return passed


def safety_reason(sample, previous):
    if sample["headroom_gib"] < 0.5:
        return "commit headroom below 0.5 GiB"
    if sample["headroom_gib"] < 1 and previous["headroom_gib"] < 1:
        return "commit headroom below 1 GiB twice"
    if sample["available_gib"] < 1.5 and previous["available_gib"] < 1.5:
        return "physical availability below 1.5 GiB twice"
    return None


class Monitor:
    def __init__(self, output, process):
        self.output = output
        self.process = process
        self.stop = threading.Event()
        self.cause = None
        self.action_lock = threading.Lock()
        self.case = "pre-load"
        self.guard_ready = threading.Event()
        self.threads = [threading.Thread(target=self.guard, daemon=True),
                        threading.Thread(target=self.telemetry, daemon=True)]

    def abort(self, reason):
        with self.action_lock:
            if self.cause is None:
                self.cause = reason
                print(f"Safety stop: {reason}", flush=True)
                try:
                    with (self.output / "stop.json").open("x", encoding="utf-8") as handle:
                        json.dump({"time": time.time(), "case": self.case, "reason": reason}, handle)
                finally:
                    v1.kill_own_tree(self.process)

    def guard(self):
        try:
            prev = {"headroom_gib": float("inf"), "available_gib": float("inf")}
            with (self.output / "commit.jsonl").open("x", encoding="utf-8") as handle:
                while not self.stop.is_set():
                    started = time.monotonic()
                    row = memory()
                    row["case"] = self.case
                    write_row(handle, row)
                    reason = safety_reason(row, prev)
                    if reason:
                        self.abort(reason)
                        return
                    self.guard_ready.set()
                    prev = row
                    self.stop.wait(max(0, 0.5 - (time.monotonic() - started)))
        except (OSError, ValueError) as exc:
            self.abort(f"commit monitor error: {type(exc).__name__}")

    def telemetry(self):
        sampler = WindowsSampler()
        handles = {}
        for name in ("adapter_dedicated_bytes", "adapter_shared_bytes"):
            handle = c.c_void_p()
            if sampler.query and sampler.pdh.PdhAddEnglishCounterW(
                sampler.query, GPU_COUNTERS[name], 0, c.byref(handle)
            ) == 0:
                handles[name] = handle
        api_failures = impaired = 0
        try:
            with (self.output / "telemetry.jsonl").open("x", encoding="utf-8") as trace, \
                    (self.output / "ollama.log").open("rb") as log:
                log.seek(0, os.SEEK_END)
                while not self.stop.is_set():
                    row = sampler.sample()
                    row["case"] = self.case
                    row["wddm"] = {name: series(sampler, handle) for name, handle in handles.items()}
                    started = time.monotonic()
                    reason = None
                    try:
                        row["loaded"] = v1.api(PORT, "/api/ps", timeout=1)["models"]
                        api_failures = 0
                    except (OSError, KeyError, ValueError):
                        api_failures += 1
                        row["probe_error"] = True
                    row["probe_s"] = time.monotonic() - started
                    impaired = impaired + 1 if row.get("pages_out_per_s", 0) >= 256 and row["probe_s"] >= 0.5 else 0
                    if api_failures >= 2:
                        reason = "two failed loopback probes"
                    elif impaired >= 3:
                        reason = "sustained page output with slow loopback probes"
                    latest = log.read(256_000).lower()
                    if any(marker in latest for marker in (b"out of memory", b"cuda driver error",
                                                            b"cuda error:", b"failed to allocate")):
                        reason = "runner reported allocation or CUDA failure"
                    write_row(trace, row)
                    if reason:
                        self.abort(reason)
                        return
                    self.stop.wait(0.6)
        except (OSError, ValueError) as exc:
            self.abort(f"telemetry monitor error: {type(exc).__name__}")
        finally:
            sampler.close()

    def start(self):
        for thread in self.threads:
            thread.start()
        if not self.guard_ready.wait(3):
            self.abort("commit monitor did not become ready")

    def close(self):
        self.stop.set()
        for thread in self.threads:
            thread.join(3)

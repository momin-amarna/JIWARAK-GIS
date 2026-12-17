"""Loopback client for the pinned Ollama runtime."""

import json
import subprocess
import time
import urllib.request

REGISTRY_DIGEST = "2bfd38a7daaf4b1037efe517ccb73d1a3bbd4822cf89f1a82be1569050a114e0"


LOCAL_DIGEST = "2506fc962873ce25ee9aa95c6d69babe97f1a0d308ef48cba743182ca8356ce9"


OLLAMA_VERSION = "0.40.21"


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(port, path, data=None, timeout=5):
    payload = None if data is None else json.dumps(data, ensure_ascii=False).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=payload)
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    with OPENER.open(req, timeout=timeout) as response:
        return json.load(response)


def kill_own_tree(process):
    if process.poll() is None:
        subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
        process.wait(timeout=20)


def wait_ready(process, port, logs):
    for _ in range(120):
        if process.poll() is not None:
            raise RuntimeError("Ollama exited before the loopback API became ready")
        try:
            version = api(port, "/api/version", timeout=1)
            if version["version"] != OLLAMA_VERSION:
                raise RuntimeError(f"Unexpected Ollama version: {version}")
            if "Ollama cloud disabled: true" in logs.read_text(encoding="utf-8", errors="replace"):
                return version
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError("Ollama loopback API and explicit cloud-disable evidence did not become ready")

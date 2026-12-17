"""Guarded single-use Ollama sessions on the existing loopback runtime."""

import json
import os
import socket
import subprocess
import time
import uuid

from app.core import CONFIG, VAR
from app import evidence as acceptance

from app import ollama_client as local
from app.guards import Monitor, PORT, memory, preflight

EMBEDDING = "qwen3-embedding:0.6b-q8_0"
MODEL_8B = "qwen3:8b-q4_K_M"
MODEL_4B = CONFIG["llm_model"]
DEFAULT_MODEL_MODE = "4b-thinking" if CONFIG["llm_thinking"] else "4b"
DIGESTS = {
    EMBEDDING: {"ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d"},
    MODEL_8B: {"500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
               "b3d9ba7c899cfd112df2574c6a91458a70b724c5e4e50dfffd75574b2d1648e7"},
    MODEL_4B: {local.REGISTRY_DIGEST, local.LOCAL_DIGEST},
}


class ModelUnavailable(RuntimeError):
    def __init__(self, message, status="error"):
        super().__init__(message)
        self.status = status


def qualify(model, evidence, deadline):
    if time.monotonic() + (17 if model == MODEL_8B else 1) >= deadline:
        raise ModelUnavailable("المهلة المتبقية غير كافية لبدء الاستدلال.")
    if model == MODEL_8B:
        if not preflight(evidence):
            raise ModelUnavailable("لم يجتز نموذج 8B فحص الذاكرة المعتمد.")
    else:
        # Commit headroom and available RAM, in GiB.
        minimum = (5.2, 4.0) if model == MODEL_4B else (2.0, 2.0)
        sample = memory()
        evidence.write_text(json.dumps(sample), encoding="utf-8")
        acceptance.record("resources", stage=evidence.stem, sample=sample)
        if sample["headroom_gib"] < minimum[0] or sample["available_gib"] < minimum[1]:
            raise ModelUnavailable("الذاكرة المتاحة الآن لا تكفي للتحليل. جرّب مرة ثانية بعد انتهاء العمل الجاري على الجهاز.",
                                   status="resource_unavailable")


def call(model, path, body, deadline, *, warm_probe=False):
    if model not in DIGESTS:
        raise ModelUnavailable("النموذج غير معتمد لهذا التشغيل.")
    evidence = VAR / "core-model" / time.strftime("%Y%m%d-%H%M%S")
    evidence = evidence.with_name(f"{evidence.name}-{uuid.uuid4().hex[:8]}")
    evidence.mkdir(parents=True)
    qualify(model, evidence / "before.jsonl", deadline)
    try:
        with socket.socket() as check:
            check.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            check.bind(("127.0.0.1", PORT))
    except OSError:
        raise ModelUnavailable("منفذ Ollama المحلي مستخدم. لم يغيَّر أي خادم آخر.") from None
    log_path = evidence / "ollama.log"
    env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{PORT}", "OLLAMA_NO_CLOUD": "1",
           "OLLAMA_MODELS": str(VAR / "ollama/models"), "OLLAMA_NUM_PARALLEL": "1",
           "OLLAMA_MAX_LOADED_MODELS": "1"}
    executable = VAR / "tools/ollama-v0.40.21/ollama.exe"
    with log_path.open("xb") as log:
        try:
            process = subprocess.Popen([executable, "serve"], env=env, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as exc:
            raise ModelUnavailable("تعذّر تشغيل Ollama. تحقّق من ملفات المحرّك المحلي وصلاحيات التشغيل.") from exc
        monitor = None
        started = time.monotonic()
        try:
            try:
                local.wait_ready(process, PORT, log_path)
            except RuntimeError as exc:
                raise ModelUnavailable("لم يجهز Ollama المحلي. تحقّق من الإصدار والمنفذ ثم أعد المحاولة.") from exc
            startup = log_path.read_text(encoding="utf-8")
            if ("Listening on 127.0.0.1" not in startup or "Ollama cloud disabled: true" not in startup
                    or local.api(PORT, "/api/version")["version"] != "0.40.21"):
                raise ModelUnavailable("تعذر تأكيد إعداد Ollama المحلي.")
            tags = local.api(PORT, "/api/tags")["models"]
            if not any(row["name"].casefold() == model.casefold() and row["digest"] in DIGESTS[model]
                       for row in tags):
                raise ModelUnavailable("لم تتطابق بصمة النموذج المحلي.")
            if local.api(PORT, "/api/ps")["models"]:
                raise ModelUnavailable("يتطلب التشغيل إخلاء النموذج السابق أولًا.")
            monitor = Monitor(evidence, process)
            monitor.start()
            qualify(model, evidence / "before-load.jsonl", deadline)
            remaining = min(CONFIG["llm_request_timeout_s"], deadline - time.monotonic())
            if remaining <= 0 or monitor.cause:
                raise ModelUnavailable("توقّف التشغيل عند حد الموارد أو المهلة.")
            monitor.case = model
            payload = {**body, "model": model, "keep_alive": "15s" if warm_probe else 0}
            response = local.api(PORT, path, payload, timeout=remaining)
            if warm_probe:
                resident = local.api(PORT, "/api/ps", timeout=2)["models"]
                if monitor.cause or not any(row.get("name", row.get("model")) == model for row in resident):
                    raise ModelUnavailable("لم تُثبت إقامة النموذج في اختبار القياس.")
                remaining = min(CONFIG["llm_request_timeout_s"], deadline - time.monotonic())
                if remaining <= 0:
                    raise ModelUnavailable("انتهت مهلة اختبار القياس.")
                second = local.api(PORT, path, {**payload, "keep_alive": 0}, timeout=remaining)
                acceptance.record("warm_probe", resident=[{field: row.get(field) for field in ("name", "size", "size_vram")}
                                  for row in resident], cold_load_ns=response.get("load_duration"),
                                  warm_load_ns=second.get("load_duration"), cold_total_ns=response.get("total_duration"),
                                  warm_total_ns=second.get("total_duration"))
            if monitor.cause or time.monotonic() > deadline:
                raise ModelUnavailable("توقّف التشغيل عند حد الموارد أو المهلة.")
            for _ in range(16):
                if not local.api(PORT, "/api/ps")["models"]:
                    break
                time.sleep(0.15)
            else:
                raise ModelUnavailable("تعذّر تأكيد إخلاء النموذج.")
            receipt = {
                "model": model, "elapsed_s": time.monotonic() - started, "unloaded": True,
                "thinking": body.get("think"), "context": body["options"].get("num_ctx"),
                "execution_ns": response.get("total_duration"), "tokens": response.get("eval_count"),
                "input_tokens": response.get("prompt_eval_count"),
                "load_ns": response.get("load_duration"),
            }
            (evidence / "summary.json").write_text(json.dumps(receipt), encoding="utf-8")
            acceptance.record("model_run", **receipt)
            return response
        except (OSError, ValueError, KeyError) as exc:
            raise ModelUnavailable("فشل طلب Ollama المحلي أو انتهت مهلته.") from exc
        finally:
            if monitor:
                monitor.close()
            local.kill_own_tree(process)


def embedding(inputs, deadline):
    import numpy as np
    result = call(EMBEDDING, "/api/embed", {
        "input": inputs, "truncate": False, "dimensions": 1024, "options": {"num_ctx": 1024, "num_gpu": 0},
    }, deadline)
    vectors = np.asarray(result["embeddings"], dtype=np.float32)
    if (vectors.shape != (len(inputs), 1024) or not np.isfinite(vectors).all()
            or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3)):
        raise ModelUnavailable("الأبعاد أو القيم المعادة من نموذج التضمين غير صالحة.")
    return vectors

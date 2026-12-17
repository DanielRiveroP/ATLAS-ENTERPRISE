"""A local inference contract and an Ollama adapter with bounded HTTP responses."""

from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
import json
import re
from time import monotonic, sleep
from typing import Protocol

from .config import Settings, validate_model
from .hardware import MIB, Hardware, ResourcesBusy, detect


class ModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class Generation:
    model: str
    digest: str
    text: str
    reason: str | None
    tokens: int | None = None
    duration_ns: int | None = None
    eval_duration_ns: int | None = None
    load_duration_ns: int | None = None


class ModelGateway(Protocol):
    def generate(self, model: str | None, prompt: str, *, schema: dict | None = None,
                 purpose: str | None = None) -> Generation: ...


class Ollama:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _request(self, path: str, payload: dict | None = None) -> dict:
        connection = HTTPConnection(
            "127.0.0.1", self.settings.ollama_port, timeout=self.settings.timeout_seconds
        )
        try:
            if payload is None:
                connection.request("GET", path)
            else:
                body = json.dumps(payload).encode("utf-8")
                connection.request("POST", path, body=body, headers={"Content-Type": "application/json"})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ModelError(f"Ollama devolvió HTTP {response.status} en {path}.")
                data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise ModelError("La respuesta de Ollama supera el límite de bytes.")
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ModelError("Formato de respuesta de Ollama inválido.")
            return result
        except (OSError, HTTPException, ValueError, RecursionError) as error:
            raise ModelError(f"Ollama local no disponible o respuesta inválida en {path}.") from error
        finally:
            connection.close()

    def _models(self, path: str) -> list[dict]:
        models = self._request(path).get("models")
        if not isinstance(models, list) or not all(isinstance(item, dict) for item in models):
            raise ModelError("Inventario de modelos no válido.")
        return models

    def _local_model(self, model: str) -> tuple[str, int]:
        validate_model(model)
        for item in self._models("/api/tags"):
            if item.get("model", item.get("name")) != model:
                continue
            digest = item.get("digest")
            size = item.get("size")
            details = item.get("details")
            if (
                item.get("remote_host") or item.get("remote_model")
                or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
                or not isinstance(details, dict) or details.get("format") != "gguf"
                or type(size) is not int or size <= 0
            ):
                raise ModelError("El inventario no confirma un modelo GGUF local con digest válido.")
            return digest, size
        raise ModelError(f"Modelo local ausente: {model}. ATLAS no descarga modelos automáticamente.")

    def version(self) -> str:
        version = self._request("/api/version").get("version")
        if not isinstance(version, str) or not version.strip():
            raise ModelError("Ollama no informó de su versión.")
        return version

    def check(self) -> dict:
        return {
            "version": self.version(),
            "model": self.settings.model_for("generate"),
            "digest": self._local_model(self.settings.model_for("generate"))[0],
            "running_models": self._models("/api/ps"),
        }

    def _admit(self, model: str, weight: int, hardware: Hardware, resident: dict) -> None:
        settings = self.settings
        weight_mib = (weight + MIB - 1) // MIB
        # Planning estimate, not an allocator bound. Ollama allocates KV cache and work buffers.
        overhead = 512 + settings.context_tokens // 4
        total_bytes, vram_bytes = resident.get("size", 0), resident.get("size_vram", 0)
        total_bytes = total_bytes if type(total_bytes) is int and total_bytes > 0 else 0
        vram_bytes = vram_bytes if type(vram_bytes) is int and vram_bytes > 0 else 0
        ram = hardware.ram_available_mib
        if settings.hardware_profile == "cpu":
            ram_required = settings.reserve_ram_mib + weight_mib + overhead
        else:
            gpu = hardware.gpu
            vram_required = settings.reserve_vram_mib + weight_mib + overhead
            if gpu is None:
                raise ResourcesBusy("La telemetría NVIDIA no está disponible para el perfil GPU.")
            if gpu.total_mib < vram_required:
                raise ModelError(f"{model} requiere {vram_required} MiB de VRAM estimada con la reserva.")
            if gpu.free_mib + vram_bytes // MIB < vram_required:
                raise ResourcesBusy(f"VRAM libre insuficiente para {model}.")
            ram_required = settings.reserve_ram_mib + max(1024, overhead)
        if hardware.ram_total_mib is not None and hardware.ram_total_mib < ram_required:
            raise ModelError(f"{model} requiere {ram_required} MiB de RAM estimada con la reserva.")
        if ram is None or ram + max(0, total_bytes - vram_bytes) // MIB < ram_required:
            raise ResourcesBusy(f"RAM disponible insuficiente o desconocida para {model}.")

    def generate(self, model: str | None, prompt: str, *, schema: dict | None = None,
                 purpose: str | None = None) -> Generation:
        model = model or self.settings.model_for(purpose or ("research" if schema else "generate"))
        digest, weight = self._local_model(model)
        if weight > self.settings.max_model_mib * MIB:
            raise ModelError(f"{model} supera el límite de pesos del perfil {self.settings.hardware_profile}.")
        running = self._models("/api/ps")
        others = {name for item in running if (name := item.get("model", item.get("name"))) != model}
        if others:
            self.unload(others)
        resident = next((item for item in running if item.get("model", item.get("name")) == model), {})
        self._admit(model, weight, detect(), resident)
        request = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": self.settings.keep_alive_seconds,
            "options": {
                "num_ctx": self.settings.context_tokens,
                "num_predict": self.settings.output_tokens,
            },
        }
        if self.settings.hardware_profile == "cpu":
            request["options"]["num_gpu"] = 0
        if schema is not None:
            request["format"] = schema
        if schema is not None or purpose == "coding":
            request["options"]["temperature"] = 0
        if model.startswith("qwen3:"):
            request["think"] = False
        result = self._request("/api/generate", request)
        output = result.get("response")
        reason = result.get("done_reason")
        if (
            result.get("done") is not True or result.get("model") != model
            or not isinstance(output, str) or not output.strip()
            or (reason is not None and not isinstance(reason, str))
            or result.get("remote_host") or result.get("remote_model")
        ):
            raise ModelError("Ollama no devolvió una generación final válida.")
        if self._local_model(model)[0] != digest:
            raise ModelError("El digest del modelo cambió durante la generación.")
        def metric(name: str) -> int | None:
            value = result.get(name)
            return value if type(value) is int and value >= 0 else None
        return Generation(
            model, digest, output, reason, metric("eval_count"), metric("total_duration"),
            metric("eval_duration"), metric("load_duration"),
        )

    def unload(self, models: set[str] | None = None) -> None:
        running = self._models("/api/ps")
        names = {item.get("model", item.get("name")) for item in running}
        if not all(isinstance(name, str) for name in names):
            raise ModelError("Ollama no identificó todos los modelos residentes.")
        models = names if models is None else models
        for model in sorted(models):
            if any(item.get("model", item.get("name")) == model for item in running):
                self._local_model(model)
                result = self._request("/api/generate", {
                    "model": model, "keep_alive": 0, "stream": False,
                })
                if result.get("done") is not True or result.get("done_reason") != "unload":
                    raise ModelError(f"Ollama no confirmó la descarga de {model}.")
        deadline = monotonic() + 3
        while any(item.get("model", item.get("name")) in models for item in self._models("/api/ps")):
            if monotonic() >= deadline:
                raise ModelError("Ollama todavía tiene modelos de ATLAS residentes.")
            sleep(0.1)

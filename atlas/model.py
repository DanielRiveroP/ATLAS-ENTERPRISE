"""A local inference contract and an Ollama adapter with bounded HTTP responses."""

from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
import json
import re
from time import monotonic, sleep
from typing import Protocol

from .config import Settings, validate_model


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


class ModelGateway(Protocol):
    def generate(self, model: str, prompt: str, *, schema: dict | None = None) -> Generation: ...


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

    def _local_digest(self, model: str) -> str:
        validate_model(model)
        for item in self._models("/api/tags"):
            if item.get("model", item.get("name")) != model:
                continue
            digest = item.get("digest")
            details = item.get("details")
            if (
                item.get("remote_host") or item.get("remote_model")
                or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
                or not isinstance(details, dict) or details.get("format") != "gguf"
            ):
                raise ModelError("El inventario no confirma un modelo GGUF local con digest válido.")
            return digest
        raise ModelError(f"Modelo local ausente: {model}. ATLAS no descarga modelos automáticamente.")

    def check(self) -> dict:
        version = self._request("/api/version").get("version")
        if not isinstance(version, str) or not version.strip():
            raise ModelError("Ollama no informó de su versión.")
        return {
            "version": version,
            "model": self.settings.model,
            "digest": self._local_digest(self.settings.model),
            "running_models": self._models("/api/ps"),
        }

    def generate(self, model: str, prompt: str, *, schema: dict | None = None) -> Generation:
        digest = self._local_digest(model)
        request = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": 0,
            "options": {
                "num_ctx": self.settings.context_tokens,
                "num_predict": self.settings.output_tokens,
            },
        }
        if schema is not None:
            request["format"] = schema
            request["options"]["temperature"] = 0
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
        if self._local_digest(model) != digest:
            raise ModelError("El digest del modelo cambió durante la generación.")
        tokens, duration = result.get("eval_count"), result.get("total_duration")
        return Generation(
            model, digest, output, reason,
            tokens if type(tokens) is int else None, duration if type(duration) is int else None,
        )

    def unload(self, models: set[str]) -> None:
        running = self._models("/api/ps")
        for model in sorted(models):
            if any(item.get("model", item.get("name")) == model for item in running):
                self._local_digest(model)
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

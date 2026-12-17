"""Execution policy and a process-wide inference slot for a local data directory."""

from contextlib import contextmanager
from dataclasses import asdict
import errno
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from .config import validate_model
from .discovery import run_discovery
from .discovery_store import DiscoveryStore
from .hardware import ResourcesBusy
from .model import ModelError, ModelGateway
from .research import investigate
from .research_store import DISCOVERY, RESEARCH, ResearchStore
from .store import Store

GENERATE = ("generate", 1)


class WorkerBusy(RuntimeError):
    pass


@contextmanager
def worker_slot(data_dir: Path):
    # The OS releases this lock even when a worker is killed.
    with (data_dir / "worker.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                if error.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise WorkerBusy("Hay un worker activo. Vuelve a comprobar al terminar.") from error
                raise
            yield
        else:
            import fcntl

            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise WorkerBusy("Hay un worker activo. Vuelve a comprobar al terminar.") from error
            yield


@lru_cache(maxsize=1)
def runtime_account() -> str:
    if hasattr(os, "getuid"):
        return str(os.getuid())
    # A launcher may inherit another account's USERPROFILE. Use the actual token on Windows.
    output = subprocess.run(
        ["whoami.exe", "/user", "/fo", "csv", "/nh"],
        capture_output=True, text=True, timeout=4, check=False,
    )
    sid = re.search(r"S-\d+(?:-\d+)+", output.stdout)
    if output.returncode != 0 or sid is None:
        raise RuntimeError("No se pudo identificar la cuenta de Windows para el bloqueo de inferencia.")
    return sid[0]


def runtime_dir() -> Path:
    return Path(tempfile.gettempdir()) / f"atlas-inference-{runtime_account()}"


@contextmanager
def inference_slot():
    # All ATLAS data directories of this OS account share the device slot.
    directory = runtime_dir()
    directory.mkdir(mode=0o700, exist_ok=True)
    with worker_slot(directory):
        yield


def gaming_flag(enabled: bool | None = None) -> bool:
    marker = runtime_dir() / "gaming"
    if enabled is True:
        marker.parent.mkdir(mode=0o700, exist_ok=True)
        marker.touch()
    elif enabled is False:
        marker.unlink(missing_ok=True)
    return marker.exists()


def validate_identifier(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", value):
        raise ValueError("Identificador inválido. Usa hasta 80 letras ASCII, números, puntos, guiones o _.")
    return value


def validate_text(text: str) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > 4000 or "\x00" in text:
        raise ValueError("Se requiere texto de 1 a 4000 caracteres sin NUL.")
    return text


def execute(store: Store, gateway: ModelGateway) -> dict:
    with worker_slot(store.path.parent), inference_slot():
        if gaming_flag() or store.gaming():
            return {"state": "paused"}
        research = ResearchStore(store)
        research.dispatch_due()
        job = store.claim(replayable={GENERATE, RESEARCH, DISCOVERY})
        if job is None:
            return {"state": "paused" if store.gaming() else "idle"}
        job_id = job["id"]
        try:
            payload = json.loads(job["payload"])
            if not isinstance(payload, dict):
                raise ValueError("La carga de trabajo debe ser un objeto JSON.")
            match job["kind"], job["version"]:
                case kind if kind == GENERATE:
                    if set(payload) - {"prompt", "model", "purpose"} or not {"prompt", "model"} <= payload.keys():
                        raise ValueError("La carga de la tarea no corresponde a generate v1.")
                    model = payload["model"]
                    if model is not None:
                        validate_model(model)
                    purpose = payload.get("purpose", "generate")
                    if purpose not in ("generate", "coding"):
                        raise ValueError("El propósito de la tarea no está habilitado.")
                    prompt = validate_text(payload["prompt"])
                    generation = (gateway.generate(model, prompt, purpose="coding") if purpose == "coding"
                                  else gateway.generate(model, prompt))
                    result = asdict(generation)
                case kind if kind == RESEARCH:
                    result = investigate(research, gateway, job, payload)
                case kind if kind == DISCOVERY:
                    result = run_discovery(DiscoveryStore(store), gateway, job, payload,
                                           paused=lambda: gaming_flag() or store.gaming())
                case _:
                    raise ValueError("El trabajo no tiene una capacidad habilitada.")
        except ResourcesBusy as error:
            store.defer(job_id, str(error))
            return {"id": job_id, "state": "deferred", "error": str(error)}
        except (ValueError, ModelError) as error:
            store.finish(job_id, error=str(error))
            return {"id": job_id, "state": "failed", "error": str(error)}
        if job["kind"] in {RESEARCH[0], DISCOVERY[0]} and result["state"] in {
            "analysis_unavailable", "sources_unavailable",
        }:
            error = result.get("error", "Ninguna fuente de investigación respondió correctamente.")
            store.finish(job_id, error=error)
            return {"id": job_id, "state": "failed", "result": result}
        store.finish(job_id, result=result)
        return {"id": job_id, "state": "done", "result": result}

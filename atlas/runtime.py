"""Execution policy and a process-wide inference slot for a local data directory."""

from contextlib import contextmanager
from dataclasses import asdict
import errno
import json
import os
from pathlib import Path
import re

from .config import validate_model
from .model import ModelError, ModelGateway
from .research import investigate
from .research_store import RESEARCH, ResearchStore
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


def validate_identifier(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", value):
        raise ValueError("Identificador inválido. Usa hasta 80 letras ASCII, números, puntos, guiones o _.")
    return value


def validate_text(text: str) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > 4000 or "\x00" in text:
        raise ValueError("Se requiere texto de 1 a 4000 caracteres sin NUL.")
    return text


def execute(store: Store, gateway: ModelGateway) -> dict:
    with worker_slot(store.path.parent):
        research = ResearchStore(store)
        if not store.gaming():
            research.dispatch_due()
        job = store.claim(replayable={GENERATE, RESEARCH})
        if job is None:
            return {"state": "paused" if store.gaming() else "idle"}
        job_id = job["id"]
        try:
            payload = json.loads(job["payload"])
            if not isinstance(payload, dict):
                raise ValueError("La carga de trabajo debe ser un objeto JSON.")
            match job["kind"], job["version"]:
                case kind if kind == GENERATE:
                    if set(payload) != {"prompt", "model"}:
                        raise ValueError("La carga de la tarea no corresponde a generate v1.")
                    model = validate_model(payload["model"])
                    prompt = validate_text(payload["prompt"])
                    result = asdict(gateway.generate(model, prompt))
                case kind if kind == RESEARCH:
                    result = investigate(research, gateway, job, payload)
                case _:
                    raise ValueError("El trabajo no tiene una capacidad habilitada.")
        except (ValueError, ModelError) as error:
            store.finish(job_id, error=str(error))
            return {"id": job_id, "state": "failed", "error": str(error)}
        if job["kind"] == RESEARCH[0] and result["state"] in {"analysis_unavailable", "sources_unavailable"}:
            error = result.get("error", "Ninguna fuente de investigación respondió correctamente.")
            store.finish(job_id, error=error)
            return {"id": job_id, "state": "failed", "result": result}
        store.finish(job_id, result=result)
        return {"id": job_id, "state": "done", "result": result}

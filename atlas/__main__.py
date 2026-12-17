"""Owner-only command line entry point."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys
import time
from uuid import uuid4

from .config import Settings
from .model import Ollama
from .research import profile
from .research_store import RESEARCH, ResearchStore
from .runtime import GENERATE, WorkerBusy, execute, validate_identifier, validate_text, worker_slot
from .store import Store


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python -m atlas", description="Núcleo local de ATLAS Enterprise.")
    root.add_argument("--config", type=Path, help="Ruta a la configuración TOML.")
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("init", "doctor", "status", "audit"):
        commands.add_parser(name)
    ask = commands.add_parser("enqueue")
    ask.add_argument("project", type=validate_identifier)
    ask.add_argument("prompt", type=validate_text)
    ask.add_argument("--key", type=validate_identifier, help="Clave de idempotencia dentro del proyecto.")
    work = commands.add_parser("work")
    work.add_argument("--watch", action="store_true", help="Procesa la cola en primer plano.")
    jobs = commands.add_parser("jobs")
    jobs.add_argument("project", type=validate_identifier)
    remember = commands.add_parser("remember")
    remember.add_argument("project", type=validate_identifier)
    remember.add_argument("text", type=validate_text)
    memory = commands.add_parser("memory")
    memory.add_argument("project", type=validate_identifier)
    gaming = commands.add_parser("gaming")
    gaming.add_argument("mode", choices=("on", "off"))
    commands.add_parser("backup").add_argument("target", type=Path)
    research = commands.add_parser("research", help="Investiga oportunidades en fuentes públicas.")
    actions = research.add_subparsers(dest="action", required=True)
    for action in ("run", "schedule"):
        setup = actions.add_parser(action)
        setup.add_argument("project", type=validate_identifier)
        setup.add_argument("topic")
        setup.add_argument("--term", dest="terms", action="append", required=True)
        if action == "schedule":
            setup.add_argument("--every-hours", type=int, required=True)
    for action in ("pause", "rank"):
        actions.add_parser(action).add_argument("project", type=validate_identifier)
    actions.add_parser("schedules")
    actions.add_parser("show").add_argument("job", type=validate_identifier)
    request = actions.add_parser("request")
    request.add_argument("opportunity", type=validate_identifier)
    request.add_argument("target", type=validate_identifier)
    approve = actions.add_parser("approve")
    approve.add_argument("request", type=validate_identifier)
    approve.add_argument("--digest", required=True)
    actions.add_parser("projects")
    return root


def report(result: dict | list) -> None:
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


def run_research(args: argparse.Namespace, settings: Settings, store: Store) -> None:
    research = ResearchStore(store)
    match args.action:
        case "run" | "schedule":
            payload = profile(settings.model, args.topic, args.terms)
            if args.action == "run":
                report({"id": store.enqueue(args.project, *RESEARCH, uuid4().hex, payload)})
            else:
                report(research.schedule(args.project, payload, args.every_hours))
        case "pause":
            research.pause(args.project)
            report({"project": args.project, "schedule_paused": True})
        case "schedules":
            report(research.schedules())
        case "show":
            snapshot = research.run(args.job)
            if snapshot is None:
                raise ValueError("La investigación todavía no tiene una captura de fuentes.")
            snapshot["signals"] = research.evidence(snapshot["signals"])
            report(snapshot)
        case "rank":
            report(research.ranking(args.project))
        case "request":
            report(research.propose_project(args.opportunity, args.target))
        case "approve":
            report(research.approve_project(args.request, args.digest))
        case "projects":
            report(store.queries("SELECT * FROM business_projects ORDER BY opened DESC"))


def run(args: argparse.Namespace, settings: Settings, store: Store) -> int:
    ollama = Ollama(settings)
    match args.command:
        case "init":
            report({"database": str(store.path)})
        case "doctor":
            report(ollama.check())
        case "enqueue":
            job_id = store.enqueue(
                args.project, *GENERATE, args.key or uuid4().hex,
                {"model": settings.model, "prompt": args.prompt},
            )
            report({"id": job_id})
        case "work":
            while True:
                try:
                    result = execute(store, ollama)
                except WorkerBusy:
                    if not args.watch:
                        raise
                    result = {"state": "busy"}
                state = result["state"]
                if not args.watch or state in {"done", "failed"}:
                    report(result)
                if not args.watch:
                    return int(state == "failed")
                if state in {"idle", "paused", "busy"}:
                    time.sleep(2)
        case "jobs":
            report(store.jobs(args.project))
        case "audit":
            report(store.queries("SELECT * FROM audit ORDER BY id DESC LIMIT 100"))
        case "status":
            report({
                "gaming": store.gaming(),
                "queue": store.queries("SELECT state, COUNT(*) AS count FROM jobs GROUP BY state"),
            })
        case "remember":
            report({"id": store.remember(args.project, args.text)})
        case "memory":
            report(store.memories(args.project))
        case "gaming":
            enable = args.mode == "on"
            if enable:
                store.gaming(True)
            with worker_slot(settings.data_dir):
                store.gaming(enable)
                if enable:
                    ollama.unload(store.used_models() | {settings.model})
            report({"gaming": enable, "atlas_models_unloaded": True} if enable else {"gaming": False})
        case "backup":
            store.backup(args.target)
            report({"backup": str(args.target.resolve())})
        case "research":
            run_research(args, settings, store)
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        settings = Settings.load(args.config)
        return run(args, settings, Store(settings.data_dir))
    except (ValueError, RuntimeError, sqlite3.Error, OSError) as error:
        print(f"ATLAS: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

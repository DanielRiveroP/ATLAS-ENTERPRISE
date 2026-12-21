"""Owner-only command line entry point."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import sys
import time
import tomllib
from uuid import uuid4

from .benchmark import benchmark
from .config import Settings, validate_model
from .discovery import options as discovery_options, spanish
from .discovery_store import DiscoveryStore, PORTFOLIO
from .hardware import detect
from .model import Ollama
from .research import profile
from .research_store import DISCOVERY, RESEARCH, ResearchStore
from .runtime import (
    GENERATE, WorkerBusy, execute, gaming_flag, inference_slot,
    validate_identifier, validate_text, worker_slot,
)
from .store import Store


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python -m atlas", description="Núcleo local de ATLAS Enterprise.")
    root.add_argument("--config", type=Path, help="Ruta a la configuración TOML.")
    commands = root.add_subparsers(dest="command", required=True)
    from .desk import install
    install(commands)
    for name in ("init", "doctor", "hardware", "status", "audit"):
        commands.add_parser(name)
    ask = commands.add_parser("enqueue")
    ask.add_argument("project", type=validate_identifier)
    ask.add_argument("prompt", type=validate_text)
    ask.add_argument("--key", type=validate_identifier, help="Clave de idempotencia dentro del proyecto.")
    ask.add_argument("--purpose", choices=("generate", "coding"), default="generate")
    ask.add_argument("--model", type=validate_model, help="Fija el modelo para esta tarea.")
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
    commands.add_parser("follow-profile").add_argument("project", type=validate_identifier)
    bench = commands.add_parser("benchmark", help="Mide modelos ya instalados sin usar Internet.")
    bench.add_argument("--model", type=validate_model, action="append", default=[])
    bench.add_argument("--trials", type=int, default=1)
    bench.add_argument("--output", type=Path)
    research = commands.add_parser("research", help="Investiga oportunidades en fuentes públicas.")
    actions = research.add_subparsers(dest="action", required=True)
    for action in ("run", "schedule"):
        setup = actions.add_parser(action)
        setup.add_argument("project", type=validate_identifier)
        setup.add_argument("topic")
        setup.add_argument("--term", dest="terms", action="append", required=True)
        setup.add_argument("--model", type=validate_model, help="Fija el modelo del trabajo o programa.")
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
    discovery = commands.add_parser("discovery", help="Descubrimiento autónomo de negocios digitales.")
    portfolio = discovery.add_subparsers(dest="action", required=True)
    for action in ("run", "schedule"):
        setup = portfolio.add_parser(action)
        setup.add_argument("--model", type=validate_model)
        setup.add_argument("--without-model", action="store_true", help="Usa solo evidencias y reglas de análisis.")
        if action == "schedule":
            setup.add_argument("--every-hours", type=int, default=24)
    for action in ("inbox", "archive", "pause", "status"):
        portfolio.add_parser(action)
    portfolio.add_parser("report").add_argument("--limit", type=int, default=5)
    show = portfolio.add_parser("show")
    show.add_argument("key", type=validate_identifier)
    show.add_argument("--json", action="store_true")
    request = portfolio.add_parser("request")
    request.add_argument("key", type=validate_identifier)
    request.add_argument("target", type=validate_identifier)
    confirm = portfolio.add_parser("approve")
    confirm.add_argument("request", type=validate_identifier)
    confirm.add_argument("--digest", required=True)
    reject = portfolio.add_parser("reject")
    reject.add_argument("key", type=validate_identifier)
    reject.add_argument("--reason", type=validate_text, required=True)
    economic = portfolio.add_parser("economics")
    economic.add_argument("key", type=validate_identifier)
    economic.add_argument("inputs", type=Path)
    return root


def report(result: dict | list) -> None:
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


def run_research(args: argparse.Namespace, store: Store) -> None:
    research = ResearchStore(store)
    match args.action:
        case "run" | "schedule":
            payload = profile(args.model, args.topic, args.terms)
            if args.action == "run":
                report({"id": store.enqueue(args.project, *RESEARCH, uuid4().hex, payload)})
            else:
                report(research.schedule(args.project, payload, args.every_hours))
        case "pause":
            research.pause(args.project)
            report({"project": args.project, "schedule_paused": True})
        case "schedules":
            report([row for row in research.schedules() if row["kind"] == RESEARCH[0]])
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


def run_portfolio(args: argparse.Namespace, store: Store) -> None:
    discovery = DiscoveryStore(store)
    match args.action:
        case "run" | "schedule":
            payload = discovery_options(args.model, not args.without_model)
            if args.action == "run":
                report({"id": store.enqueue(PORTFOLIO, *DISCOVERY, uuid4().hex, payload)})
            else:
                report(discovery.research.schedule(PORTFOLIO, payload, args.every_hours, DISCOVERY))
        case "status":
            report({"schedule": [row for row in discovery.research.schedules() if row["kind"] == DISCOVERY[0]],
                    "jobs": store.jobs(PORTFOLIO), "pending": len(discovery.pending())})
        case "pause":
            discovery.research.pause(PORTFOLIO, DISCOVERY)
            report({"schedule_paused": True})
        case "inbox":
            report([asdict(card) for card in discovery.pending()])
        case "report":
            if not 1 <= args.limit <= 20:
                raise ValueError("El informe admite entre una y veinte propuestas.")
            cards = discovery.pending()[:args.limit]
            print("\n\n".join(spanish(discovery.get(card.key)) for card in cards)
                  if cards else "Todavía no hay propuestas pendientes.")
        case "archive":
            report([row for row in discovery.cases() if row["state"] in {"discarded", "unavailable", "rejected"}])
        case "show":
            card = discovery.get(args.key)
            if args.json:
                report(card)
            else:
                print(spanish(card))
        case "request":
            report(discovery.prepare(args.key, args.target))
        case "approve":
            report(discovery.confirm(args.request, args.digest))
        case "reject":
            discovery.reject(args.key, args.reason)
            report({"key": args.key, "state": "rejected"})
        case "economics":
            with args.inputs.open("rb") as source:
                report(discovery.set_economics(args.key, tomllib.load(source)))


def run(args: argparse.Namespace, settings: Settings, store: Store) -> int:
    ollama = Ollama(settings)
    match args.command:
        case "radar" | "voice" | "desk":
            from .desk import launch
            return launch(args, store, ollama)
        case "init":
            report({"database": str(store.path)})
        case "doctor":
            report(ollama.check())
        case "enqueue":
            payload = {"model": args.model, "prompt": args.prompt}
            if args.purpose == "coding":
                payload["purpose"] = args.purpose
            job_id = store.enqueue(
                args.project, *GENERATE, args.key or uuid4().hex,
                payload,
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
                if not args.watch or state in {"done", "failed", "deferred"}:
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
                "gaming": store.gaming() or gaming_flag(),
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
                gaming_flag(True)
            with worker_slot(settings.data_dir), inference_slot():
                store.gaming(enable)
                if enable:
                    gaming_flag(True)
                    ollama.unload()
                else:
                    gaming_flag(False)
            report({"gaming": enable, "atlas_models_unloaded": True} if enable else {"gaming": False})
        case "backup":
            store.backup(args.target)
            report({"backup": str(args.target.resolve())})
        case "follow-profile":
            with worker_slot(settings.data_dir):
                report(store.follow_profile(args.project))
        case "benchmark":
            with worker_slot(settings.data_dir), inference_slot():
                if store.gaming() or gaming_flag():
                    raise ValueError("Desactiva el modo gaming antes de medir.")
                result = benchmark(ollama, settings, args.model, args.trials)
            if args.output is not None:
                with args.output.open("x", encoding="utf-8") as file:
                    json.dump(result, file, ensure_ascii=False, indent=2)
                    file.write("\n")
            report(result)
            return int(not any(
                "error" not in row[case] for row in result["trials"] for case in ("research", "coding")
            ))
        case "research":
            run_research(args, store)
        case "discovery":
            run_portfolio(args, store)
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        if args.command == "hardware":
            hardware = detect()
            settings = Settings.load(args.config, hardware=hardware)
            report(asdict(hardware) | {
                "active_profile": settings.hardware_profile,
                "models": {task: settings.model_for(task) for task in ("generate", "research", "coding")},
                "context_tokens": settings.context_tokens,
                "output_tokens": settings.output_tokens,
                "max_model_mib": settings.max_model_mib,
                "reserve_vram_mib": settings.reserve_vram_mib,
                "reserve_ram_mib": settings.reserve_ram_mib,
                "keep_alive_seconds": settings.keep_alive_seconds,
            })
            return 0
        settings = Settings.load(args.config)
        return run(args, settings, Store(settings.data_dir))
    except (ValueError, RuntimeError, sqlite3.Error, OSError) as error:
        print(f"ATLAS: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

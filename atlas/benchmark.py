"""Reproducible, offline inference benchmarks for locally installed models."""

import ast
from dataclasses import asdict
import operator
import re
from threading import Event, Thread
from time import perf_counter

from .config import Settings
from .hardware import ResourcesBusy, detect
from .model import ModelError, Ollama
from .research import ASSESSMENTS, suggest

DESKTOP_CANDIDATES = ("qwen3:8b", "qwen2.5:7b", "qwen2.5-coder:7b")
FIXTURE = [
    {"id": "test-a", "title": "Talleres prueban un registro de citas",
     "excerpt": "Encuesta sintética: registrar citas manualmente aumenta el trabajo administrativo.",
     "kind": "encuesta ficticia"},
    {"id": "test-b", "title": "Un taller automatiza los avisos",
     "excerpt": "Caso sintético: un taller prueba avisos automáticos, sin datos de ventas.",
     "kind": "caso ficticio"},
]
CODE_PROMPT = (
    "Escribe únicamente Python. Define def total(price, quantity, discount): con una sola "
    "sentencia return. Los argumentos son enteros en céntimos o unidades. Devuelve precio "
    "por cantidad menos descuento, con mínimo cero. Usa max, sin otras funciones ni importaciones."
)
CASES = ((100, 2, 15, 185), (40, 1, 50, 0), (0, 9, 0, 0), (25, 4, 0, 100), (19, 3, 5, 52))
OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}


def code_score(source: str) -> int:
    stripped = re.fullmatch(r"```(?:python)?\s+([\s\S]*?)```", source.strip(), flags=re.IGNORECASE)
    if stripped:
        source = stripped[1]

    def value(node, variables):
        if isinstance(node, ast.Name) and node.id in variables:
            return variables[node.id]
        if isinstance(node, ast.Constant) and type(node.value) is int and abs(node.value) < 1000:
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](value(node.left, variables), value(node.right, variables))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "max" and len(node.args) == 2 and not node.keywords):
            return max(value(arg, variables) for arg in node.args)
        raise ValueError("Expresión fuera del caso de prueba.")

    try:
        tree = ast.parse(source)
        if len(list(ast.walk(tree))) > 60:
            return 0
        match tree.body:
            case [ast.FunctionDef(name="total", args=args, body=[ast.Return(value=expression)])]:
                names = [arg.arg for arg in args.args]
                if names != ["price", "quantity", "discount"] or any(
                    (args.posonlyargs, args.kwonlyargs, args.vararg, args.kwarg, args.defaults,
                     args.kw_defaults, tree.body[0].decorator_list)
                ):
                    return 0
                return sum(value(expression, dict(zip(names, case[:3]))) == case[3] for case in CASES)
            case _:
                return 0
    except (SyntaxError, ValueError, RecursionError):
        return 0


def metrics(tokens: int | None, generation_ns: int | None, load_ns: int | None) -> dict:
    return {
        "output_tokens": tokens,
        "tokens_per_second": round(tokens * 1e9 / generation_ns, 2) if tokens and generation_ns else None,
        "load_ms": round(load_ns / 1e6, 1) if load_ns is not None else None,
    }


def measure(operation) -> dict:
    stop = Event()
    initial = detect()
    peak_vram = None
    min_ram = initial.ram_available_mib

    def observe():
        nonlocal peak_vram, min_ram
        while not stop.is_set():
            reading = detect()
            if reading.gpu is not None:
                used = reading.gpu.total_mib - reading.gpu.free_mib
                peak_vram = used if peak_vram is None else max(peak_vram, used)
            if reading.ram_available_mib is not None:
                min_ram = (reading.ram_available_mib if min_ram is None
                           else min(min_ram, reading.ram_available_mib))
            stop.wait(0.35)

    thread = Thread(target=observe, daemon=True)
    start = perf_counter()
    thread.start()
    try:
        details = operation()
    except (ModelError, ResourcesBusy, ValueError) as error:
        details = {"error": str(error)}
    finally:
        stop.set()
        thread.join()
    return details | {
        "wall_ms": round((perf_counter() - start) * 1000, 1),
        "gpu_baseline_used_mib": initial.gpu.total_mib - initial.gpu.free_mib if initial.gpu else None,
        "gpu_peak_sampled_used_mib": peak_vram,
        "ram_baseline_available_mib": initial.ram_available_mib,
        "ram_min_sampled_available_mib": min_ram,
    }


def benchmark(ollama: Ollama, settings: Settings, models: list[str], trials: int) -> dict:
    hardware = detect()
    if not 1 <= trials <= 5:
        raise ValueError("El número de repeticiones debe estar entre una y cinco.")
    version = ollama.version()
    if not models:
        models = list(DESKTOP_CANDIDATES) if settings.hardware_profile == "desktop8" else [
            settings.model_for("research"),
        ]

    def research_case(model: str) -> dict:
        suggestion, info = suggest(ollama, model, "Gestión de citas para talleres", FIXTURE)
        return metrics(info["tokens"], info["eval_duration_ns"], info["load_duration_ns"]) | {
            "digest": info["model_digest"], "structured": True, "citation": suggestion["senal"],
            "complete_fields": len(ASSESSMENTS) - sum(
                suggestion[field].casefold().strip() == "desconocido" for field in ASSESSMENTS
            ),
            "hypothesis_for_manual_review": suggestion["propuesta"],
        }

    def coding_case(model: str) -> dict:
        result = ollama.generate(model, CODE_PROMPT, purpose="coding")
        return metrics(result.tokens, result.eval_duration_ns, result.load_duration_ns) | {
            "digest": result.digest, "passed_static_cases": code_score(result.text), "total_cases": len(CASES),
        }

    output = []
    for model in dict.fromkeys(models):
        for trial in range(1, trials + 1):
            ollama.unload()
            try:
                research = measure(lambda: research_case(model))
                coding = measure(lambda: coding_case(model))
            finally:
                ollama.unload()
            output.append({"model": model, "trial": trial, "research": research, "coding": coding})
    return {
        "profile": settings.hardware_profile, "hardware": asdict(hardware), "ollama_version": version,
        "context_tokens": settings.context_tokens, "output_tokens": settings.output_tokens,
        "research_evidence": "synthetic_fixture", "trials": output,
    }

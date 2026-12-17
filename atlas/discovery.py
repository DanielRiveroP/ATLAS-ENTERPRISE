"""Discover, contrast and report digital business opportunities without a supplied niche."""

from datetime import datetime, timezone
import re
from typing import Callable

from .config import validate_model
from .discovery_catalog import CATALOG, Lead
from .discovery_economics import scenarios
from .discovery_sources import PublicSearch, Search
from .discovery_store import DiscoveryStore, PORTFOLIO
from .hardware import ResourcesBusy
from .model import ModelError, ModelGateway
from .research import suggest
from .sources import normalize

UNITS = {
    "afiliacion": "conversión con comisión confirmada",
    "contenido_digital": "venta de la guía o curso",
    "micro_saas": "cliente de pago durante un mes",
    "productos_digitales": "venta de plantilla",
    "herramientas_web": "licencia vendida",
    "apps_moviles": "compra de la aplicación",
    "automatizacion_empresarial": "cliente atendido durante un mes",
    "videojuegos_independientes": "copia vendida",
    "emergente": "operación de pago definida al validar",
}
COMMERCIAL_SIGNALS = {
    "afiliacion": "Solicita el enlace de una alternativa tras ver la comparación.",
    "micro_saas": "Pide una prueba con su flujo y acepta discutir un precio.",
    "productos_digitales": "Solicita acceder a la plantilla o una reserva sin pago.",
    "herramientas_web": "Pide repetir el uso o reservar una demostración de las funciones avanzadas.",
    "apps_moviles": "Acepta probar la aplicación en su dispositivo y explica qué pagaría por resolver.",
    "automatizacion_empresarial": "Pide un piloto con sus reglas tras ver el prototipo sintético.",
    "contenido_digital": "Solicita la siguiente lección o información de compra.",
    "videojuegos_independientes": "Pide acceso a la siguiente versión o expresa intención concreta de comprar.",
    "emergente": "Solicita probar la nueva tarea y explica qué alternativa sustituiría.",
}
EMERGING_SCANS = (
    Search("stack", "chrome extension", "webapps"),
    Search("stack", "spreadsheet template", "webapps", "activity"),
    Search("stack", "widget", "android", "creation"),
    Search("stack", "integration API", "stackoverflow", "activity"),
)


def options(model: str | None = None, enrich: bool = True) -> dict:
    if model is not None:
        validate_model(model)
    if type(enrich) is not bool:
        raise ValueError("enrich debe ser booleano.")
    return {"model": model, "enrich": enrich}


def relevant(lead: Lead, rows: list[dict]) -> list[dict]:
    picked, urls, titles = [], set(), set()
    for row in rows:
        title = normalize(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", row["title"]))
        # A GitHub description can mention a workflow as an incidental example. Require the
        # repository's own name to identify the relevant task before counting it as an alternative.
        subject = title if row.get("source") == "github" else normalize(f"{title} {row['excerpt']}")
        text = f" {subject} "
        if (row["kind"] == "alternative" and lead.alternative_phrases
                and not any(f" {phrase} " in text for phrase in lead.alternative_phrases)):
            continue
        matches = [next((term for term in group if f" {term} " in text), None) for group in lead.required]
        if all(matches) and row["url"] not in urls and title not in titles:
            urls.add(row["url"])
            titles.add(title)
            picked.append(row | {"matched_concepts": matches})
    return picked


def priority(problems: list[dict], alternatives: list[dict]) -> dict:
    now = datetime.now(timezone.utc)
    recent = 0
    for item in problems:
        if item["published"] and 0 <= (now - datetime.fromisoformat(item["published"])).days <= 365:
            recent += 1
    return {
        "problem_signals": min(len(problems), 4) * 10,
        "recent_problem_signals": min(recent, 3) * 5,
        "contrast_catalogues": min(len({row["publisher"] for row in alternatives}), 3) * 10,
        "relevant_alternatives": min(len(alternatives), 3) * 5,
    }


def run_discovery(store: DiscoveryStore, gateway: ModelGateway, job: dict, payload: dict,
                  paused: Callable[[], bool], search_client: PublicSearch | None = None) -> dict:
    if job["project"] != PORTFOLIO or payload.keys() != {"model", "enrich"}:
        raise ValueError("Carga de Business Discovery inválida.")
    settings = options(payload["model"], payload["enrich"])
    job_id = job["id"]
    store.begin(job_id)
    saved = store.research.run(job_id)
    if saved["result"] is not None:
        return saved["result"]
    client = search_client or PublicSearch()

    def lookup(query: Search) -> tuple[list[dict], dict]:
        if paused():
            raise ResourcesBusy("Descubrimiento en pausa para gaming.")
        address = query.endpoint()
        stored = store.cached(address)
        if stored is not None:
            return stored
        rows, receipt = client.lookup(query)
        store.cache(address, rows, receipt)
        return rows, receipt

    tried_model = store.model_attempted(job_id)

    def examine(lead: Lead, signal: dict | None = None, scan_receipt: dict | None = None) -> dict:
        nonlocal tried_model
        existing = store.skip(job_id, lead.key)
        if existing is not None:
            return existing
        problem_rows, demand_receipt = lookup(lead.demand)
        problems = relevant(lead, ([signal] if signal is not None else []) + problem_rows)
        receipts = [demand_receipt]
        if scan_receipt is not None:
            receipts.insert(0, scan_receipt)
        alt_rows = []
        if problems:
            for query in lead.alternatives:
                rows, receipt = lookup(query)
                alt_rows.extend(rows)
                receipts.append(receipt)
        alternatives = relevant(lead, alt_rows)
        report = {"title": lead.title, "queries": receipts,
                  "observed": problems[:5] + alternatives[:5],
                  "filtered_or_duplicate": len(problem_rows) + int(signal is not None) + len(alt_rows)
                  - len(problems) - len(alternatives)}
        if not problems or not alternatives:
            unavailable = any("error" in receipt or receipt.get("partial") for receipt in receipts)
            report["reason"] = (
                "Consulta incompleta por disponibilidad o cuota." if unavailable else
                "Sin un problema directamente coincidente." if not problems else
                "Sin alternativas directamente coincidentes para contrastar."
            )
            return store.save(job_id, lead.key, lead.family, "unavailable" if unavailable else "discarded", report)

        breakdown = priority(problems, alternatives)
        report |= {
            "score": sum(breakdown.values()), "ranking": breakdown,
            "status": "hipotesis_por_validar",
            "hypotheses": {
                "demanda": "Hay problemas publicados sobre esta tarea. Falta medir frecuencia y disposición a pagar.",
                "publico_objetivo": lead.audience,
                "competencia": "Alternativas localizadas en los catálogos consultados. Falta probar prestaciones y precios.",
                "monetizacion": lead.monetization,
                "inversion": f"Presupuestar horas y materiales para {lead.prototype[0].lower() + lead.prototype[1:]}.",
                "costes_recurrentes": "Medir mantenimiento y soporte; contrastar alojamiento, licencias y comisiones si aplican.",
                "riesgos": lead.risk,
                "escalabilidad": "Comprobar el tiempo de servicio por usuario y los fallos al aumentar el volumen.",
                "automatizacion": lead.automation,
            },
            "economics": scenarios(UNITS[lead.family]),
            "validation": {
                "hypothesis": f"El público indicado obtiene un resultado útil con {lead.title[0].lower() + lead.title[1:]}.",
                "prototype": lead.prototype,
                "method": "Comparar el flujo de demostración con la alternativa más cercana usando el mismo material de prueba.",
                "metric": lead.metric,
                "commercial_signal": COMMERCIAL_SIGNALS[lead.family],
                "decision": "Umbral propuesto: en tres sesiones autorizadas, observar dos tareas completadas "
                            "y al menos una señal comercial. Registrar el tamaño de muestra y revisar antes "
                            "de contactar, publicar o cobrar.",
                "external_budget_eur": 0,
                "estimated_cost": "Presupuesto de trabajo propuesto: hasta dos horas de preparación y revisión local. "
                                  "El coste humano efectivo se registra después; gasto externo previsto: cero.",
            },
            "model_analysis": {"state": "not_requested"},
        }
        if settings["enrich"] and not tried_model:
            if paused():
                raise ResourcesBusy("Descubrimiento en pausa para gaming.")
            tried_model = True
            try:
                proposed_evidence = problems[:2] + alternatives[:2]
                proposal, metadata = suggest(gateway, settings["model"], lead.title, proposed_evidence)
            except (ResourcesBusy, ModelError, ValueError) as exc:
                report["model_analysis"] = {"state": "unavailable", "reason": str(exc)}
            else:
                report["model_analysis"] = {
                    "state": "hypothesis", "metadata": metadata, "note": proposal,
                }
        return store.save(job_id, lead.key, lead.family, "pending", report)

    results = [examine(lead) for lead in CATALOG]
    adaptive_scan = store.check(job_id, "emerging-scan")
    if adaptive_scan is None:
        cadence = store.ordinal(job_id)
        source = EMERGING_SCANS[cadence % len(EMERGING_SCANS)]
        if cadence >= len(EMERGING_SCANS) and source.sort == "relevance":
            source = Search(source.provider, source.query, source.site, "activity")
        questions, receipt = lookup(source)
        candidates = []
        for row in questions:
            planned = emerging(row, source.site)
            if planned and planned.key not in candidates:
                candidates.append(planned.key)
                results.append(examine(planned, row, receipt))
            if len(candidates) == 2:
                break
        adaptive_scan = store.record_check(job_id, "emerging-scan", {
            "key": "emerging-scan", "state": "observed", "candidates": candidates, "queries": [receipt],
        })
    else:
        results.extend(store.check(job_id, key) for key in adaptive_scan["candidates"])
    summary = {"state": "complete", "leads": results, "emerging": adaptive_scan,
               "new_proposals": sum(item["state"] == "pending" for item in results),
               "pending_total": len(store.pending())}
    if results and all(item["state"] == "unavailable" for item in results):
        summary["state"] = "sources_unavailable"
    store.research.finish(job_id, PORTFOLIO, summary)
    return summary


def emerging(row: dict, site: str = "webapps") -> Lead | None:
    title = normalize(row["title"])
    formats = {"extension": "Extensión", "widget": "Complemento visual", "plugin": "Complemento",
               "template": "Plantilla", "integration": "Integración"}
    words = title.split()
    kind = next((name for name in formats if name in words), None)
    if kind is None:
        return None
    actions = {"highlight", "reader", "download", "bookmark", "export", "import", "convert", "organize",
               "schedule", "capture", "filter", "batch", "sort", "format", "merge", "translate", "sync"}
    stop = {"browser", "chrome", "firefox", "looking", "which", "extension",
            "widget", "plugin", "would", "there", "available", "google", "template", "integration",
            "using", "instead", "allows", "platform", "please", "cannot", "something", "between",
            "difference", "different", "allow", "disable", "enable", "default", "these", "extension",
            "installed", "possible", "problem", "specific", "question", "better", "alternative"}
    action = next((word for word in words if word in actions), None)
    subject = next((word for word in words if re.fullmatch(r"[a-z]{5,22}", word)
                    and word not in stop and word not in actions), None)
    if action is None or subject is None:
        return None
    anchors = [action, subject]
    query = " ".join(anchors)
    return Lead(
        "emergente-" + "-".join(sorted(anchors)), "emergente",
        f"{formats[kind]} para la tarea «{query}»",
        "Usuarios de la aplicación o extensión mencionada en la pregunta pública",
        Search("stack", f"{kind} {query}", site),
        (Search("github", f"{kind} {query}"),),
        tuple((term,) for term in anchors),
        "Intentos completados y diferencia de tiempo frente a la alternativa encontrada",
        "Confundir una petición puntual con uso repetido y asumir permisos excesivos",
        "Aislar una sola tarea con datos de demostración y revisar la salida",
        "Comparar licencia única, integración o servicio antes de plantear un cobro",
        "Un prototipo privado que reproduce la tarea de la pregunta sin solicitar permisos",
    )


def spanish(case: dict) -> str:
    report = case["report"]
    states = {"pending": "pendiente de autorización", "authorized": "validación autorizada",
              "discarded": "descartada", "unavailable": "búsqueda incompleta", "rejected": "rechazada"}
    lines = [f"# {report['title']}", "",
             f"Modelo de negocio · {case['family'].replace('_', ' ')}",
             f"Estado · {states[case['state']]}"]
    if reason := report.get("reason"):
        lines.extend(["", f"Motivo: {reason}"])
    if "hypotheses" in report:
        lines.extend(["", f"Prioridad de investigación: {report['score']}/100.", "", "## Hipótesis"])
        lines.extend(f"- {key.replace('_', ' ').capitalize()}: {value}"
                     for key, value in report["hypotheses"].items())
        lines.extend(["", "## Experimento privado"])
        lines.extend(f"- {key.replace('_', ' ').capitalize()}: {value}"
                     for key, value in report["validation"].items())
        economics = report["economics"]
        lines.extend(["", "## Escenarios económicos en EUR",
                      f"Unidad · {economics['unit']}",
                      "La falta de datos se indica como desconocido."])
        labels = {"unit_revenue": "Ingreso unitario", "unit_cost": "Coste variable unitario",
                  "monthly_fixed": "Costes fijos mensuales", "upfront": "Inversión inicial"}
        lines.extend(f"- {label} · {economics['inputs'][key] or 'desconocido'}"
                     for key, label in labels.items())
        for scenario in economics["scenarios"]:
            operating = scenario["operating_eur"] if scenario["operating_eur"] is not None else "desconocido"
            first = scenario["first_month_eur"] if scenario["first_month_eur"] is not None else "desconocido"
            units = scenario["units_month"] if scenario["units_month"] is not None else "desconocidas"
            lines.append(f"- {scenario['name'].replace('_', ' ').capitalize()} · {units} unidades, "
                         f"margen operativo {operating}, saldo inicial {first}")
        lines.append(f"- Base declarada: {economics['basis'] or 'pendiente de presupuestos o datos de venta'}.")
        lines.append(economics["limitations"])
        analysis = report.get("model_analysis", {})
        if analysis.get("state") == "unavailable":
            lines.extend(["", f"Complemento del modelo local pendiente · {analysis['reason']}"])
        elif analysis.get("state") == "hypothesis":
            lines.extend(["", f"Hipótesis adicional del modelo local · {analysis['note']['propuesta']}"])
    lines.extend(["", "## Evidencias directas"])
    lines.extend(f"- {item['publisher']} ({'problema reportado' if item['kind'] == 'problem' else 'alternativa listada'}): "
                 f"{item['title']} — {item['url']}" for item in report["observed"])
    if not report["observed"]:
        lines.append("Sin referencias que superen el filtro de relevancia.")
    return "\n".join(lines)

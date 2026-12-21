"""Notion CRM: compare, review a concrete batch, insert only. No model or voice authority."""
from hashlib import sha256
from http.client import HTTPSConnection, HTTPException
import json
import os
import secrets
from time import monotonic, sleep
from uuid import UUID

from .radar import key, compact
from .store import encode


def destination():
    try:
        return str(UUID(os.environ.get("ATLAS_NOTION_SOURCE", "")))
    except ValueError as exc:
        raise ValueError("Configura ATLAS_NOTION_SOURCE con el ID de la fuente Companies.") from exc


def notion(path, payload, *, token=None):
    token = (token or os.environ.get("NOTION_TOKEN", "")).strip()
    if not token:
        raise ValueError("Falta NOTION_TOKEN en esta sesión.")
    if not token.isascii() or not token.isprintable():
        raise ValueError("El formato del token no es válido.")
    for attempt in range(4):
        sleep(0.45)
        conn = HTTPSConnection("api.notion.com", timeout=30)
        try:
            conn.request("POST", "/v1/" + path, json.dumps(payload).encode(),
                         {"Authorization": "Bearer " + token, "Content-Type": "application/json",
                          "Notion-Version": "2026-03-11"})
            with conn.getresponse() as r:
                if r.status == 429:
                    sleep(max(1, min(60, int(r.getheader("Retry-After", "3")))))
                    continue
                if r.status // 100 != 2:
                    raise RuntimeError(f"Notion HTTP {r.status}. Comprueba conexión, permisos y columnas.")
                obj = json.loads(r.read(12_000_001))
                if not isinstance(obj, dict):
                    raise ValueError("Formato de Notion inesperado")
                return obj
        except HTTPException as e:
            raise RuntimeError("Notion no confirmó la operación. Comprueba el CRM.") from e
        finally:
            conn.close()
    raise RuntimeError("Se alcanzó la cuota de Notion. Espera antes de volver a comprobar.")


def existing(source, post):
    body = {"page_size": 50}
    names, cursors = set(), set()
    while True:
        response = post(f"data_sources/{source}/query", body)
        if not isinstance(response.get("results"), list) or type(response.get("has_more")) is not bool:
            raise ValueError("Consulta incompleta de Notion.")
        for item in response["results"]:
            title = item.get("properties", {}).get("Empresa", {}).get("title")
            if not isinstance(title, list):
                raise ValueError("La fuente debe tener una columna título Empresa.")
            names.add(key("".join(part.get("plain_text", "") for part in title)))
        if not response["has_more"]:
            return names
        cursor = response.get("next_cursor")
        if not cursor or cursor in cursors:
            raise ValueError("Paginación incompleta. No se crean fichas.")
        cursors.add(cursor)
        body["start_cursor"] = cursor


def page(source, lead):
    def rich(text):
        return [{"type": "text", "text": {"content": text[:1800]}}]
    notes = ["Radar25 · Revisión pendiente", lead["origin"], lead["fetched"],
             "Referencias " + ", ".join(lead["refs"])[:440],
             "Confirmar canales de venta, frecuencia de revisión y tiempo dedicado."]
    for hit in lead["sites"][:1]:
        notes.append(f"Web candidata sin verificar · {hit['url']} · {hit['source']} · {hit['match']}")
    return {"parent": {"type": "data_source_id", "data_source_id": source}, "properties": {
        "Empresa": {"title": rich(lead["name"])},
        "Uso": {"multi_select": [{"name": "Prospección"}]},
        "Etapa": {"select": {"name": "Por contactar"}},
        "Sector": {"rich_text": rich(", ".join(lead["types"]))},
        "Notas": {"rich_text": rich("\n".join(notes))},
    }}


def approve(batch):
    digest = sha256(encode({"altas": batch, "coste": 0}).encode()).hexdigest()[:12]
    print(json.dumps(batch, indent=2, ensure_ascii=False))
    challenge = f"ALTA {digest} {secrets.token_hex(2)}"
    print(f"Coste externo previsto 0 €. Crear {len(batch)} fichas en Notion. Caduca en 120 s.")
    start = monotonic()
    try:
        answer = input(f"Confirma en esta terminal con {challenge} o pulsa Intro para cancelar > ")
    except EOFError:
        return False
    return monotonic() - start <= 120 and answer.strip() == challenge


def sync(radar, *, write=False, limit=5, post=notion, confirm=approve):
    if not 1 <= limit <= 20:
        raise ValueError("Tamaño del lote entre 1 y 20.")
    source = destination()
    names = existing(source, post)
    candidates = [i for i in radar.leads() if not i["remote"] and i["key"] not in names][:limit]
    batch = [page(source, i) for i in candidates]
    result = {"source": source, "proposed": [i["name"] for i in candidates], "inserted": 0}
    if not batch or not write or not confirm(batch):
        return result
    # Reserve before each POST. Do not retry an uncertain create after a crash.
    for lead, payload in zip(candidates, batch):
        marker = "pending:" + source
        with radar.store.transaction() as db:
            row = db.execute("SELECT entry FROM radar_leads WHERE key=? AND active AND remote IS NULL",
                             (lead["key"],)).fetchone()
            if not row or page(source, json.loads(row["entry"])) != payload:
                raise RuntimeError("El lote ha cambiado. Repite la revisión.")
            db.execute("UPDATE radar_leads SET remote=? WHERE key=?", (marker, lead["key"]))
            radar.store.event(db, "owner", "radar.authorized", sha256(encode(payload).encode()).hexdigest())
        try:
            created = post("pages", payload)
            remote = str(UUID(created.get("id", "")))
        except (ValueError, OSError, RuntimeError, TypeError) as err:
            raise RuntimeError("Alta incierta de " + compact(lead["name"]) +
                               ". Revisa Notion y usa radar reconcile. " + str(err)) from err
        with radar.store.transaction() as db:
            db.execute("UPDATE radar_leads SET remote=? WHERE key=?", (remote, lead["key"]))
            radar.store.event(db, "owner", "radar.inserted", remote)
        result["inserted"] += 1
    return result


def reconcile(radar, post=notion):
    source = destination()
    marker = "pending:" + source
    names = existing(source, post)
    resolved = []
    for lead in radar.leads():
        if lead["remote"] != marker:
            continue
        found = lead["key"] in names
        if not found and input("Comprueba en Notion que no existe " + lead["name"] +
                               ". Escribe REVISADO para permitir otra propuesta > ") != "REVISADO":
            continue
        with radar.store.transaction() as db:
            db.execute("UPDATE radar_leads SET remote=? WHERE key=? AND remote=?",
                       ("existing:" + source if found else None, lead["key"], marker))
            radar.store.event(db, "owner", "radar.reconciled", lead["key"])
        resolved.append(lead["name"])
    return {"reviewed": resolved}

"""Radar25: public catalogs -> review queue. Never follows untrusted links."""
import csv
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from io import StringIO
import json
from pathlib import Path
import re
from time import sleep, time
import unicodedata
from urllib.parse import urlencode, urlsplit

from .store import encode

REGISTRY = "https://datos.canarias.es/catalogos/general/dataset/46d17de9-4644-4e3f-bc07-aadfca2a2758/resource/b56bdbed-8ce8-419d-ad78-78230cf20f65/download/actividades-de-turismo-activo-inscritas-en-el-registro-general-turistico.csv"
ORIGIN = "https://datos.canarias.es/catalogos/general/dataset/actividades-de-turismo-activo-inscritas-en-el-registro-general-turistico-de-canarias/resource/b56bdbed-8ce8-419d-ad78-78230cf20f65"
QUERY = ('[out:json][timeout:35];(nwr["name"]["website"](27.99,-16.94,28.61,-16.1);'
         'nwr["name"]["contact:website"](27.99,-16.94,28.61,-16.1););out tags;')
OSM = "https://overpass-api.de/api/interpreter?" + urlencode({"data": QUERY})
TYPES = "Kayak,Buceo,Parapente,Rutas En Quads,Snorkel"
AGENT = "ATLAS-Enterprise/0.4 (https://github.com/DanielRiveroP/ATLAS-ENTERPRISE)"


def compact(s, limit=240):
    return " ".join("".join(c if c.isprintable() else " " for c in str(s)).split())[:limit]


def key(s):
    return " ".join(re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", s).encode(
        "ascii", "ignore").decode().lower()))


def website(url):
    if not isinstance(url, str) or len(url) > 500 or re.search(r'[\s\\<>"\x00-\x1f]', url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if (parts.scheme not in ("https", "http") or parts.username is not None
                or parts.port is not None or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host)
                or host.endswith((".local", ".internal", ".localhost", ".test"))):
            return None
        return f"{parts.scheme}://{host}{parts.path}".rstrip("/")
    except ValueError:
        return None


def fetch(url, limit=12_000_000):
    parts = urlsplit(url)
    if url in (REGISTRY, OSM):
        conn = HTTPSConnection(parts.hostname, timeout=45)
    elif parts.scheme == "http" and parts.hostname == "127.0.0.1" and parts.path == "/search":
        conn = HTTPConnection("127.0.0.1", parts.port, timeout=15)
    else:
        raise ValueError("Fuente no habilitada")
    try:
        conn.request("GET", parts.path + ("?" + parts.query if parts.query else ""),
                     headers={"User-Agent": AGENT, "Accept-Encoding": "identity"})
        with conn.getresponse() as r:
            if r.status != 200:
                raise RuntimeError(f"{parts.hostname} devolvió HTTP {r.status}")
            data = r.read(limit + 1)
            if len(data) > limit:
                raise ValueError("Catálogo demasiado grande")
            return data
    except HTTPException as e:
        raise RuntimeError("Respuesta HTTP incompleta") from e
    finally:
        conn.close()


def parse(data, types=TYPES, java=False):
    reader = csv.DictReader(StringIO(data.decode("utf-8-sig"), newline=""), delimiter=";")
    fields = (["Nombre comercial", "Actividades", "Referencias"] if java else
              ["actividad_nombre_comercial", "actividad_tipo", "actividad_id", "direccion_isla_nombre"])
    if not set(fields).issubset(reader.fieldnames or []):
        raise ValueError("Cabecera inesperada. Comprueba el CSV antes de importar.")
    wanted = {key(t) for t in types.split(",") if key(t)}
    result = {}
    for row in reader:
        if not java and key(row[fields[3]] or "") != "tenerife":
            continue
        name, activities, refs = [compact(row[f] or "", 1500) for f in fields[:3]]
        if java:
            name = name.removeprefix("'")
        k = key(name)
        valid = {s.strip() for s in activities.split(",") if key(s) in wanted}
        if not valid or not k or name.upper() == "_U" or len(name) > 250 or not refs:
            continue
        entry = result.setdefault(k, {"name": name, "types": set(), "refs": set(), "sites": []})
        entry["types"].update(valid)
        entry["refs"].update(refs.split(" / "))
    for obj in result.values():
        for f in ("types", "refs"):
            obj[f] = sorted(obj[f])
    if not result:
        raise ValueError("Sin coincidencias. Se conserva la última importación.")
    return result


def map_sites(data):
    doc = json.loads(data)
    if not isinstance(doc, dict) or doc.get("remark") or not isinstance(doc.get("elements"), list):
        raise ValueError("Respuesta incompleta de OpenStreetMap")
    sites = {}
    for item in doc["elements"]:
        if not isinstance(item, dict) or not isinstance(item.get("tags", {}), dict):
            continue
        tags = item.get("tags", {})
        link = website(tags.get("website") or tags.get("contact:website"))
        name = key(tags.get("name", ""))
        if link and len(name) >= 5 and item.get("type") in ("node", "way", "relation"):
            sites.setdefault(name, []).append({
                "url": link, "source": f"https://www.openstreetmap.org/{item['type']}/{int(item['id'])}",
                "match": "nombre coincidente en Tenerife · © OpenStreetMap contributors",
            })
    return sites


def search_local(company, port):
    query = company["name"] + " Tenerife " + company["types"][0]
    params = urlencode({"q": query, "format": "json", "language": "es"})
    data = json.loads(fetch(f"http://127.0.0.1:{port}/search?{params}", 1_000_000))
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("Activa el formato JSON de SearXNG")
    hits = []
    for item in data["results"][:12]:
        if not isinstance(item, dict):
            continue
        link = website(item.get("url"))
        if not link:
            continue
        title = compact(item.get("title", ""))
        snippet = compact(item.get("content", ""))
        if key(company["name"]) not in key(title + " " + snippet):
            continue
        if any(s["url"] == link for s in hits):
            continue
        hits.append({"url": link, "source": "SearXNG · " + title, "extract": snippet,
                     "match": "mención en resultados, puede ser un intermediario"})
    return hits[:3]


class Radar:
    def __init__(self, store):
        self.store = store
        with store.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS radar_leads (key TEXT PRIMARY KEY, entry TEXT NOT NULL,"
                       " active INTEGER NOT NULL, remote TEXT, checked INTEGER DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS radar_cache (id TEXT PRIMARY KEY, saved INTEGER, value TEXT)")

    def index(self):
        rows = self.store.queries("SELECT * FROM radar_cache WHERE id='osm'")
        if rows and rows[0]["saved"] > time() - 86400:
            return json.loads(rows[0]["value"]), rows[0]["saved"]
        index = map_sites(fetch(OSM, 24_000_000))
        stamp = int(time())
        with self.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO radar_cache VALUES ('osm',?,?)", (stamp, encode(index)))
        return index, stamp

    def refresh(self, *, file=None, java=False, types=TYPES, web=True, port=None, limit=5):
        if java and not file:
            raise ValueError("Indica el CSV exportado por Radar25 con --file")
        if not 1 <= limit <= 20 or (port is not None and not 1 <= port <= 65535):
            raise ValueError("Límite o puerto fuera de rango")
        raw = Path(file).read_bytes() if file else fetch(REGISTRY)
        entries = parse(raw, types, java)
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        digest = sha256(raw).hexdigest()
        issues = []
        previous = {r["key"]: r for r in self.store.queries("SELECT * FROM radar_leads")}
        for k, item in entries.items():
            item.update(origin="CSV local" if file else ORIGIN, fetched=timestamp, checksum=digest)
            if k in previous:
                old = json.loads(previous[k]["entry"])
                if old["refs"] == item["refs"]:
                    item["sites"] = old["sites"]
        if web:
            local = self.store.path.with_name("radar-sites.local.json")
            for item in entries.values():
                item["sites"] = [s for s in item["sites"] if s["source"] != local.name]
            if local.is_file():
                try:
                    sites = json.loads(local.read_text(encoding="utf-8-sig"))
                    if not isinstance(sites, dict):
                        raise ValueError("Se esperaba un objeto JSON de nombre a URL")
                    for name, value in sites.items():
                        k, link = key(name), website(value)
                        if k in entries and link:
                            entries[k]["sites"].insert(0, {
                                "url": link, "source": local.name, "checked": int(local.stat().st_mtime),
                                "match": "nombre coincidente en lista local, por verificar"})
                except (ValueError, OSError) as err:
                    issues.append("Lista local no disponible. " + compact(err))
            try:
                index, stamp = self.index()
                for k, item in entries.items():
                    matches = [dict(hit, checked=stamp) for hit in index.get(k, [])[:3]]
                    hits = [s for s in item["sites"] if s["source"] == local.name] + matches
                    hits.extend(s for s in item["sites"] if s["source"].startswith("SearXNG"))
                    item["sites"] = list({hit["url"]: hit for hit in hits}.values())
            except (OSError, ValueError, RuntimeError, TypeError, KeyError) as err:
                issues.append("OpenStreetMap no disponible. " + compact(err))
        checked = {}
        if port:
            queue = sorted(entries, key=lambda k: (previous.get(k, {}).get("checked", 0), k))
            for k in [x for x in queue if not entries[x]["sites"]][:limit]:
                try:
                    if checked:
                        sleep(1)
                    checked[k] = int(time())
                    entries[k]["sites"] = [dict(hit, checked=checked[k])
                                           for hit in search_local(entries[k], port)]
                except (OSError, ValueError, RuntimeError, TypeError, KeyError) as err:
                    issues.append("SearXNG no disponible. " + compact(err))
                    break
        with self.store.transaction() as db:
            db.execute("UPDATE radar_leads SET active=0")
            for k, item in entries.items():
                db.execute("INSERT INTO radar_leads(key,entry,active,checked) VALUES (?,?,1,?) "
                           "ON CONFLICT(key) DO UPDATE SET entry=excluded.entry, active=1, checked=excluded.checked",
                           (k, encode(item), checked.get(k, previous.get(k, {}).get("checked", 0))))
            self.store.event(db, "owner", "radar.refresh", digest)
        return {"candidates": len(entries), "with_sites": sum(bool(i["sites"]) for i in entries.values()),
                "web_queries": len(checked), "warnings": issues, "origin": "CSV local" if file else ORIGIN,
                "time_utc": timestamp, "license": "© OpenStreetMap contributors · https://www.openstreetmap.org/copyright"}

    def leads(self):
        rows = self.store.queries("SELECT * FROM radar_leads WHERE active=1")
        items = [dict(json.loads(row["entry"]), key=row["key"], remote=row["remote"]) for row in rows]
        for item in items:
            query = '"' + item["name"] + '" Tenerife ' + item["types"][0]
            item["manual_search"] = "https://duckduckgo.com/?" + urlencode({"q": query})
        return sorted(items, key=lambda i: (-bool(i["sites"]), -len(i["types"]), i["key"]))

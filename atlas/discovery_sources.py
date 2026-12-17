"""Bounded read-only searches against documented public discovery endpoints."""

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPSConnection, HTTPException
import json
import re
from urllib.parse import urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree
import zlib

from .sources import SourceError, compact, publication_date

CAP = 1_000_000
SITES = {
    "stackoverflow": "stackoverflow.com", "webapps": "webapps.stackexchange.com",
    "wordpress": "wordpress.stackexchange.com", "android": "android.stackexchange.com",
    "gaming": "gaming.stackexchange.com",
}


@dataclass(frozen=True)
class Search:
    provider: str
    query: str
    site: str = "stackoverflow"
    sort: str = "relevance"

    def endpoint(self) -> str:
        match self.provider:
            case "stack":
                if self.site not in SITES or self.sort not in {"relevance", "activity", "creation"}:
                    raise ValueError("Sitio de preguntas u orden no admitido.")
                host, path, params = "api.stackexchange.com", "/2.3/search/advanced", {
                    "site": self.site, "q": self.query, "sort": self.sort, "pagesize": 15,
                }
            case "github":
                host, path, params = "api.github.com", "/search/repositories", {
                    "q": f"{self.query} in:name,description archived:false", "per_page": 12,
                }
            case "wordpress":
                host, path, params = "api.wordpress.org", "/plugins/info/1.2/", {
                    "action": "query_plugins", "request[search]": self.query, "request[per_page]": 12,
                }
            case "apple":
                host, path, params = "itunes.apple.com", "/search", {
                    "term": self.query, "entity": "software", "country": "es", "limit": 12,
                }
            case "itch":
                if self.query not in {"sokoban", "puzzle"}:
                    raise ValueError("Etiqueta de Itch no admitida.")
                host, path, params = "itch.io", f"/games/tag-{self.query}.xml", {}
            case _:
                raise ValueError("Proveedor no admitido.")
        return urlunsplit(("https", host, path, urlencode(params), ""))


class PublicSearch:
    def __init__(self):
        self.blocked = set()

    def download(self, search: Search) -> bytes:
        if search.provider in self.blocked:
            raise SourceError("Proveedor en espera por cuota o backoff.")
        address = urlsplit(search.endpoint())
        connection = HTTPSConnection(address.hostname, timeout=9)
        try:
            connection.request("GET", urlunsplit(("", "", address.path, address.query, "")), headers={
                "User-Agent": "ATLAS-Enterprise/0.3 (public business discovery)",
                "Accept": "application/json, application/rss+xml, application/xml, text/xml",
                "Accept-Encoding": "gzip",
            })
            with connection.getresponse() as response:
                if response.status in {403, 429}:
                    self.blocked.add(search.provider)
                if response.status != 200:
                    raise SourceError(f"HTTP {response.status}")
                content = response.read(CAP + 1)
                encoding = response.getheader("Content-Encoding", "identity").lower()
        except (OSError, HTTPException) as exc:
            raise SourceError(f"Fallo de transporte ({type(exc).__name__}).") from exc
        finally:
            connection.close()
        if len(content) > CAP:
            raise SourceError("La respuesta supera un megabyte.")
        if encoding == "gzip" or content.startswith(b"\x1f\x8b"):
            try:
                inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
                content = inflater.decompress(content, CAP + 1)
            except zlib.error as exc:
                raise SourceError("Respuesta comprimida inválida.") from exc
            if len(content) > CAP or not inflater.eof:
                raise SourceError("La respuesta expandida supera el límite o está incompleta.")
        elif encoding != "identity":
            raise SourceError("Codificación HTTP no admitida.")
        return content

    def lookup(self, query: Search) -> tuple[list[dict], dict]:
        receipt = {"provider": query.provider, "query": query.query, "url": query.endpoint(),
                   "fetched": datetime.now(timezone.utc).isoformat()}
        try:
            content = self.download(query)
            receipt["sha256"] = sha256(content).hexdigest()
            normalized = self.normalize(query, content, receipt)
        except SourceError as exc:
            return [], receipt | {"error": str(exc)}
        return normalized, receipt | {"items": len(normalized)}

    def normalize(self, search: Search, content: bytes, receipt: dict) -> list[dict]:
        if search.provider == "itch":
            stripped = content.lower().replace(b"\0", b"")
            if b"<!doctype" in stripped or b"<!entity" in stripped:
                raise SourceError("Declaración XML no admitida.")
            try:
                parsed = ElementTree.fromstring(content)
            except ElementTree.ParseError as exc:
                raise SourceError("RSS inválido.") from exc
            if parsed.tag != "rss" or parsed.find("channel") is None:
                raise SourceError("Canal RSS inválido.")
            items = [
                {"title": item.findtext("title"), "link": item.findtext("link"),
                 "description": item.findtext("description"), "pubDate": item.findtext("pubDate")}
                for item in parsed.findall("./channel/item")[:15]
            ]
        else:
            try:
                parsed = json.loads(content)
            except (ValueError, RecursionError) as exc:
                raise SourceError("Respuesta JSON inválida.") from exc
            if not isinstance(parsed, dict):
                raise SourceError("Respuesta JSON no es un objeto.")
            if (parsed.get("backoff") or parsed.get("quota_remaining") == 0):
                self.blocked.add(search.provider)
            if parsed.get("incomplete_results") is True:
                receipt["partial"] = True
            fields = {"stack": "items", "github": "items", "wordpress": "plugins", "apple": "results"}
            items = parsed.get(fields[search.provider])
            if not isinstance(items, list):
                raise SourceError("La respuesta no contiene el listado esperado.")
        return [record for item in items[:15] if isinstance(item, dict)
                if (record := normalize_item(search, item, receipt)) is not None]


def clean(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return compact("".join(c if c.isprintable() else " " for c in value), limit)


def url_for(provider: str, url: str, site: str) -> str:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port is not None:
            return ""
    except ValueError:
        return ""
    match provider:
        case "stack":
            match_id = re.match(r"^/questions/(\d{1,15})(?:/|$)", parsed.path)
            return f"https://{host}/questions/{match_id[1]}" if host == SITES[site] and match_id else ""
        case "github":
            valid = host == "github.com" and re.fullmatch(r"/[\w.-]+/[\w.-]+", parsed.path)
        case "wordpress":
            valid = host == "wordpress.org" and re.fullmatch(r"/plugins/[\w-]+/?", parsed.path)
        case "apple":
            valid = host == "apps.apple.com" and re.search(r"/id\d+/?$", parsed.path)
        case "itch":
            valid = bool(re.fullmatch(r"[a-z0-9-]+\.itch\.io", host) and parsed.path.count("/") == 1)
        case _:
            return ""
    return urlunsplit(("https", host, parsed.path, "", "")) if valid else ""


def normalize_item(search: Search, item: dict, receipt: dict) -> dict | None:
    excerpt = ""
    published = None
    role = "alternative"
    match search.provider:
        case "stack":
            if "closed_date" in item or "migrated_to" in item:
                return None
            title, link, publisher = item.get("title"), item.get("link"), "Stack Exchange"
            timestamp = item.get("creation_date")
            if type(timestamp) is int and 0 <= timestamp < 4_102_444_800:
                published = datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
            role = "problem"
        case "github":
            if item.get("fork") or item.get("archived"):
                return None
            title, link, publisher = item.get("name"), item.get("html_url"), "GitHub"
            excerpt, published = clean(item.get("description"), 420), item.get("created_at")
        case "wordpress":
            slug = item.get("slug")
            if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9-]+", slug):
                return None
            title, link, publisher = item.get("name"), f"https://wordpress.org/plugins/{slug}/", "WordPress.org"
            excerpt = clean(item.get("short_description"), 420)
        case "apple":
            title, link, publisher = item.get("trackName"), item.get("trackViewUrl"), "App Store"
            excerpt, published = clean(item.get("description"), 420), item.get("releaseDate")
        case "itch":
            title, link, publisher = item.get("title"), item.get("link"), "itch.io"
            excerpt, published = clean(item.get("description"), 420), item.get("pubDate")
    title = clean(title, 280)
    url = url_for(search.provider, link, search.site) if isinstance(link, str) and len(link) < 1200 else ""
    if not title or not url:
        return None
    published = publication_date(published) if isinstance(published, str) else None
    evidence_id = sha256(f"{url}\n{title}\n{excerpt}".encode()).hexdigest()
    return {
        "id": evidence_id, "source": search.provider, "publisher": publisher, "kind": role,
        "url": url, "feed_url": receipt["url"], "published": published, "fetched": receipt["fetched"],
        "title": title, "excerpt": excerpt, "feed_sha256": receipt["sha256"],
    }

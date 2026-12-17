"""Read bounded snapshots from the publishers' public syndication feeds."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html.parser import HTMLParser
from http.client import HTTPSConnection, HTTPException
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree


@dataclass(frozen=True)
class Feed:
    key: str
    publisher: str
    kind: str
    url: str
    article_hosts: tuple[str, ...]


FEEDS = (
    Feed("boe-contracts", "BOE", "contratación pública",
         "https://www.boe.es/rss/boe.php?s=5A", ("www.boe.es", "boe.es")),
    Feed("boe-aid", "BOE", "ayudas públicas",
         "https://www.boe.es/rss/canal.php?c=ayudas", ("www.boe.es", "boe.es")),
    Feed("ine", "INE", "estadísticas y notas de prensa",
         "https://www.ine.es/dyngs/Prensa/es/rssNovedades.xml", ("www.ine.es", "ine.es")),
    Feed("cnmc", "CNMC", "competencia y regulación",
         "https://blog.cnmc.es/feed/", ("blog.cnmc.es", "www.cnmc.es", "cnmc.es")),
)


class SourceError(RuntimeError):
    pass


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data: str):
        self.parts.append(data)


def compact(text: str, limit: int) -> str:
    parser = PlainText()
    parser.feed(text)
    parser.close()
    return " ".join(" ".join(parser.parts).split())[:limit]


def download(feed: Feed) -> bytes:
    # Feed URLs come only from the reviewed registry. Never follow item URLs or redirects.
    address = urlsplit(feed.url)
    connection = HTTPSConnection(address.hostname, timeout=12)
    try:
        connection.request("GET", urlunsplit(("", "", address.path, address.query, "")), headers={
            "User-Agent": "ATLAS-Enterprise/0.2 (RSS reader)",
            "Accept": "application/rss+xml, application/xml, text/xml",
            "Accept-Encoding": "identity",
        })
        with connection.getresponse() as response:
            if response.status != 200:
                raise SourceError(f"HTTP {response.status}")
            if response.getheader("Content-Encoding", "identity") != "identity":
                raise SourceError("Codificación de transporte no admitida.")
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type not in {"application/rss+xml", "application/xml", "text/xml"}:
                raise SourceError("La fuente no anunció XML.")
            data = response.read(1_000_001)
        if len(data) > 1_000_000:
            raise SourceError("La fuente supera un megabyte.")
        return data
    except (HTTPException, OSError) as exc:
        raise SourceError(f"Fallo de transporte ({type(exc).__name__}).") from exc
    finally:
        connection.close()


def article_url(feed: Feed, address: str) -> str:
    try:
        link = urlsplit(urljoin(feed.url, address.strip()))
        if (
            not address.strip() or link.scheme not in {"https", "http"}
            or link.hostname not in feed.article_hosts or link.username or link.password
            or link.port not in {None, 80, 443} or len(link.path) > 500
            or len(link.query) > 500
        ):
            return ""
    except ValueError:
        return ""
    query = [(key, value) for key, value in parse_qsl(link.query) if not key.startswith("utm_")]
    host = feed.article_hosts[0] if feed.key != "cnmc" else link.hostname
    return urlunsplit(("https", host, link.path, urlencode(sorted(query)), ""))


def publication_date(value: str) -> str | None:
    try:
        try:
            date = parsedate_to_datetime(value)
        except ValueError:
            date = datetime.fromisoformat(value)
        if date.tzinfo is None:
            return None
        return date.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        return None


def ine_date(title: str) -> str | None:
    # INE's RSS exposes a two-digit calendar date in the item title and no pubDate field.
    months = ("enero", "febrero", "marzo", "abril", "mayo", "junio",
              "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
    match = re.match(r"^(\d{1,2}) ([a-z]+) (\d{2})\.", title.lower())
    if not match or match[2] not in months:
        return None
    try:
        return date(2000 + int(match[3]), months.index(match[2]) + 1, int(match[1])).isoformat()
    except ValueError:
        return None


def normalize(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in plain if not unicodedata.combining(c))))


def parse(feed: Feed, content: bytes, terms: list[str], now: datetime) -> list[dict]:
    # Treat XML as data. Reject DTDs/entities before handing it to the parser.
    xml = content.lower().replace(b"\0", b"")
    if b"<!doctype" in xml or b"<!entity" in xml:
        raise SourceError("DTD o declaración de entidad rechazada.")
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise SourceError("RSS inválido.") from exc
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise SourceError("Formato RSS no admitido.")

    candidates = []
    feed_hash = sha256(content).hexdigest()
    for entry in channel.findall("item")[:300]:
        title = compact(entry.findtext("title", ""), 280)
        excerpt = compact(entry.findtext("description", ""), 420)
        url = article_url(feed, entry.findtext("link", ""))
        published = publication_date(
            entry.findtext("pubDate", "") or entry.findtext("{http://purl.org/dc/elements/1.1/}date", "")
        )
        if not published and feed.key == "ine":
            published = ine_date(title)
        if not title or not url:
            continue
        if published:
            age = (now.date() - date.fromisoformat(published[:10])).days
            if age > 120 or age < -1:
                continue
        haystack = f" {normalize(title + ' ' + excerpt)} "
        matches = [term for term in terms if f" {term} " in haystack]
        if not matches:
            continue
        content_hash = sha256(f"{url}\n{title}\n{excerpt}\n{published}".encode()).hexdigest()
        candidates.append({
            "id": content_hash, "source": feed.key, "publisher": feed.publisher, "kind": feed.kind,
            "feed_url": feed.url, "url": url, "published": published, "fetched": now.isoformat(),
            "title": title, "excerpt": excerpt, "feed_sha256": feed_hash,
            "matched_terms": matches,
        })
    candidates.sort(key=lambda item: (len(item["matched_terms"]), item["published"] or ""), reverse=True)
    unique = {}
    for item in candidates:
        unique.setdefault(item["url"], item)
    return list(unique.values())[:5]


def collect(terms: list[str]) -> tuple[list[dict], list[dict]]:
    entries, receipts = [], []
    for feed in FEEDS:
        now = datetime.now(timezone.utc)
        try:
            items = parse(feed, download(feed), terms, now)
        except SourceError as exc:
            receipts.append({"source": feed.key, "url": feed.url, "fetched": now.isoformat(),
                             "error": str(exc)})
        else:
            entries.extend(items)
            receipts.append({"source": feed.key, "url": feed.url, "fetched": now.isoformat(),
                             "matches": len(items)})
    return entries, receipts

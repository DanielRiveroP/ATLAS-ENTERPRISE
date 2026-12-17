from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from atlas.model import Generation
from atlas.research import FIELDS, investigate, profile, rank
from atlas.research_store import RESEARCH, ResearchStore
from atlas.runtime import execute
from atlas.sources import FEEDS, SourceError, parse
from atlas.store import SCHEMA, Store

MODEL = "qwen2.5:1.5b"
NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


class Analysis:
    def __init__(self):
        self.calls = 0
        self.answer = {key: "Hipótesis para validar con un piloto" for key in FIELDS}
        self.answer["senal"] = "E1"

    def generate(self, model, prompt, *, schema=None):
        self.calls += 1
        if not schema or "Tema y señales:" not in prompt:
            raise AssertionError("El worker no envió el contrato estructurado.")
        return Generation(model, "a" * 64, json.dumps(self.answer), "stop")


def rss(*items):
    entries = [
        f"<item><title>{title}</title><link>{url}</link><pubDate>{date}</pubDate>"
        "<description><![CDATA[<p>Anuncio de software.</p>]]></description></item>"
        for title, url, date in items
    ]
    return ("<rss><channel>" + "".join(entries) + "</channel></rss>").encode()


class ResearchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.store = Store(self.data)
        self.research = ResearchStore(self.store)
        self.gateway = Analysis()
        self.settings = profile(MODEL, "Herramientas para pymes", ["Software"])

    def sample(self):
        return [
            item
            for feed, title in zip((FEEDS[0], FEEDS[2], FEEDS[3]), (
                "Licitación de software", "Software adoptado por empresas", "Estudio de software",
            ), strict=True)
            for item in parse(
                feed, rss((title, "/prueba", "Thu, 17 Dec 2026 00:00:00 GMT")), ["software"], NOW
            )
        ]

    def enqueue(self, key="run"):
        return self.store.enqueue("pyme", *RESEARCH, key, self.settings)

    def test_rss_bounds_publisher_links_dates_and_injection_markup(self):
        items = parse(FEEDS[0], rss(
            ("Software de gestión", "http://www.boe.es/a?utm_source=x&amp;id=7",
             "Thu, 17 Dec 2026 00:00:00 GMT"),
            ("Software remoto", "http://127.0.0.1/admin", "Thu, 17 Dec 2026 00:00:00 GMT"),
            ("Software antiguo", "/antiguo", "Thu, 17 Dec 2020 00:00:00 GMT"),
        ), ["software"], NOW)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://www.boe.es/a?id=7")
        self.assertEqual(items[0]["excerpt"], "Anuncio de software.")
        self.assertEqual(len(items[0]["feed_sha256"]), 64)
        ine = parse(FEEDS[2], rss(
            ("17&amp;nbsp;Diciembre&amp;nbsp;26. Software", "/ine", ""),
        ), ["software"], NOW)
        self.assertEqual(ine[0]["published"], "2026-12-17")
        with self.assertRaises(SourceError):
            parse(FEEDS[0], b'<!DOCTYPE rss [<!ENTITY x SYSTEM "file:///test">]><rss/>', ["software"], NOW)

    def test_rank_preserves_observations_and_hypotheses_and_deduplicates(self):
        first = self.enqueue()
        with patch("atlas.research.collect", return_value=(self.sample(), [{"source": "test"}])):
            run = execute(self.store, self.gateway)
            self.enqueue("second")
            repeat = execute(self.store, self.gateway)
        self.assertEqual(run["result"]["classification"], "revisar_validacion")
        self.assertEqual(repeat["result"]["state"], "already_seen")
        report = self.research.ranking("pyme")[0]["report"]
        self.assertEqual(self.gateway.calls, 1)
        self.assertEqual(len(report["observed"]), 3)
        self.assertIn(report["hypothesis"]["senal"], [row["id"] for row in report["observed"]])
        self.assertIsNone(report["estimates"]["profit"])
        self.assertEqual(report["assessment"]["demanda"]["state"], "hypothesis")
        self.assertEqual(len(self.research.run(first)["signals"]), 3)

    def test_abstention_on_missing_sources_or_invalid_model_data(self):
        self.enqueue()
        with patch("atlas.research.collect", return_value=([], [{"error": "HTTP 429"}])):
            self.assertEqual(execute(self.store, self.gateway)["result"]["state"], "sources_unavailable")
        self.assertEqual(self.gateway.calls, 0)
        self.enqueue("bad-ref")
        gateway = Analysis()
        gateway.answer["senal"] = "E99"
        with patch("atlas.research.collect", return_value=(self.sample(), [{"source": "test"}])):
            self.assertEqual(execute(self.store, gateway)["result"]["state"], "analysis_unavailable")
        self.assertEqual(self.research.ranking("pyme"), [])

    def test_invented_amount_is_discarded_without_losing_valid_hypotheses(self):
        self.enqueue()
        self.gateway.answer["inversion"] = "100 euros"
        with patch("atlas.research.collect", return_value=(self.sample(), [{"source": "test"}])):
            self.assertEqual(execute(self.store, self.gateway)["result"]["state"], "opportunity")
        report = self.research.ranking("pyme")[0]["report"]
        self.assertEqual(report["assessment"]["inversion"], {"state": "unknown", "note": "Desconocido"})
        self.assertEqual(report["model"]["discarded_fields"], ["inversion"])
        self.assertIsNone(report["estimates"]["initial_investment"])

    def test_ranking_does_not_count_unrelated_publishers_or_advance_without_a_test(self):
        samples = self.sample()
        proposal = {"senal": samples[0]["id"], "prueba": "Comparar las alternativas"}
        samples[1]["matched_terms"] = ["turismo"]
        samples[2]["matched_terms"] = ["energia"]
        score, classification, relevant = rank(samples, ["software", "turismo", "energia"], proposal)
        self.assertEqual((score, classification, relevant), (30, "explorar", [proposal["senal"]]))
        for sample in samples:
            sample["matched_terms"] = ["software"]
        proposal["prueba"] = "Desconocido"
        self.assertEqual(rank(samples, ["software"], proposal)[1], "contrastar")

    def test_schedule_survives_restart_coalesces_and_pauses(self):
        with patch("atlas.research_store.time", return_value=100):
            self.research.schedule("pyme", self.settings, 1)
        self.research.dispatch_due(now=100)
        first = self.store.jobs("pyme")[0]["id"]
        reopened = ResearchStore(Store(self.data))
        reopened.dispatch_due(now=10_900)
        self.assertEqual(len(self.store.jobs("pyme")), 1)
        self.assertEqual(reopened.schedules()[0]["next_due"], 14_500)
        with patch("atlas.research.collect", return_value=([], [{"matches": 0}])):
            self.assertEqual(execute(self.store, self.gateway)["id"], first)
        # A new profile's due time can be checked without relying on the wall clock.
        with patch("atlas.research_store.time", return_value=20_000):
            reopened.schedule("pyme", self.settings, 1)
        reopened.dispatch_due(now=20_000)
        self.assertEqual(len(self.store.jobs("pyme")), 2)
        reopened.pause("pyme")
        reopened.dispatch_due(now=60_000)
        self.assertEqual(len(self.store.jobs("pyme")), 2)

    def test_resume_reuses_persisted_evidence(self):
        job = self.enqueue()
        row = self.store.claim({RESEARCH})
        self.research.save_snapshot(job, self.sample(), [{"source": "test"}])
        with patch("atlas.research.collect", side_effect=AssertionError("captura duplicada")):
            self.assertEqual(investigate(self.research, self.gateway, row, self.settings)["state"], "opportunity")
            self.assertEqual(execute(self.store, self.gateway)["result"]["state"], "opportunity")
        self.assertEqual(self.gateway.calls, 1)
        self.assertEqual(self.store.jobs("pyme")[0]["attempts"], 2)

    def test_authorization_binds_report_and_is_expiring_and_single_use(self):
        self.enqueue()
        with patch("atlas.research.collect", return_value=(self.sample(), [{"source": "test"}])):
            opportunity = execute(self.store, self.gateway)["result"]["opportunity"]
        with patch("atlas.research_store.time", return_value=100):
            expired = self.research.propose_project(opportunity, "validar")
        with patch("atlas.research_store.time", return_value=1000):
            with self.assertRaisesRegex(ValueError, "caducada"):
                self.research.approve_project(expired["action"]["approval"], expired["digest"])
        request = self.research.propose_project(opportunity, "validar")
        request_id = request["action"]["approval"]
        with self.assertRaisesRegex(ValueError, "no coincide"):
            self.research.approve_project(request_id, "0" * 64)
        self.assertEqual(self.store.queries("SELECT * FROM business_projects"), [])
        self.assertEqual(self.research.approve_project(request_id, request["digest"])["state"], "validation")
        with self.assertRaisesRegex(ValueError, "consumida"):
            self.research.approve_project(request_id, request["digest"])
        destination = self.data / "migration"
        destination.mkdir()
        self.store.backup(destination / "atlas.sqlite3")
        restored = Store(destination)
        self.assertEqual(restored.queries("SELECT slug FROM business_projects"), [{"slug": "validar"}])
        report = ResearchStore(restored).ranking("pyme")[0]["report"]
        self.assertEqual(report["id"], opportunity)
        self.assertEqual(len(report["observed"]), 3)

    def test_migration_preserves_existing_data(self):
        previous = self.data / "old"
        previous.mkdir()
        with closing(sqlite3.connect(previous / "atlas.sqlite3")) as db, db:
            for statement in SCHEMA:
                db.execute(statement)
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT INTO memory (id,project,text) VALUES ('old','p','keep')")
        reopened = Store(previous)
        self.assertEqual(reopened.memories("p")[0]["text"], "keep")
        self.assertEqual(ResearchStore(reopened).schedules(), [])


if __name__ == "__main__":
    unittest.main()

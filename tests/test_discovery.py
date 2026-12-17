from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from atlas.discovery import emerging, options, relevant, run_discovery, spanish
from atlas.discovery_catalog import CATALOG
from atlas.discovery_economics import scenarios
from atlas.discovery_sources import PublicSearch, Search, url_for
from atlas.discovery_store import DiscoveryStore, PORTFOLIO
from atlas.hardware import ResourcesBusy
from atlas.research_store import DISCOVERY, ResearchStore
from atlas.runtime import execute, gaming_flag
from atlas.store import Store


def item(name, title, *, kind="problem", publisher="Stack Exchange", excerpt=""):
    return {
        "id": name, "title": title, "kind": kind, "publisher": publisher, "excerpt": excerpt,
        "url": f"https://example.org/{name}", "published": datetime.now(timezone.utc).isoformat(),
    }


class FixtureSearch:
    def __init__(self):
        self.calls = []

    def lookup(self, query):
        self.calls.append(query)
        lookups = {
            ("stack", "merge csv"): [
                item("specific", "Merge CSV columns from daily exports"),
                item("duplicate", "Merge CSV columns from daily exports"),
                item("irrelevant", "How do I merge photos on Android?"),
            ],
            ("github", "csv merge"): [
                item("alternative", "CSV Merge", kind="alternative", publisher="GitHub"),
                item("unrelated", "File photo backup", kind="alternative", publisher="GitHub"),
            ],
            ("stack", "backup restore"): [item("wordpress", "Backup restore fails on WordPress")],
            ("wordpress", "backup restore"): [
                item("plugin", "WordPress Backup and Restore", kind="alternative", publisher="WordPress.org"),
            ],
            ("stack", "gmail attachments"): [item("no-match", "Can Gmail use a new signature?")],
            ("stack", "chrome extension"): [
                item("emergent", "Chrome Screen Reader extension to read aloud"),
            ],
            ("github", "extension reader screen"): [
                item("extension", "Screen Reader browser extension", kind="alternative", publisher="GitHub"),
            ],
        }
        rows = lookups.get((query.provider, query.query), [])
        return rows, {"provider": query.provider, "query": query.query, "url": query.endpoint(),
                      "items": len(rows)}


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root / "state")
        self.discovery = DiscoveryStore(self.store)
        self.source = FixtureSearch()
        lock_dir = patch("atlas.runtime.runtime_dir", return_value=self.root / "runtime")
        lock_dir.start()
        self.addCleanup(lock_dir.stop)

    def run_batch(self, key="run", *, enrich=False, gateway=None):
        payload = options(enrich=enrich)
        job = self.store.enqueue(PORTFOLIO, *DISCOVERY, key, payload)
        return run_discovery(self.discovery, gateway, {"id": job, "project": PORTFOLIO},
                             payload, lambda: False, self.source)

    def test_autonomous_proposals_filter_noise_archive_discard_and_avoid_repeat(self):
        first = self.run_batch()
        self.assertEqual(first["new_proposals"], 3)
        self.assertEqual({card.family for card in self.discovery.pending()},
                         {"afiliacion", "herramientas_web", "emergente"})
        csv_case = self.discovery.get("csv-merge")
        self.assertEqual({row["id"] for row in csv_case["report"]["observed"]}, {"specific", "alternative"})
        self.assertEqual(csv_case["report"]["filtered_or_duplicate"], 3)
        self.assertEqual(csv_case["report"]["ranking"]["problem_signals"], 10)
        self.assertIn("Hipótesis", spanish(csv_case))
        self.assertEqual(self.discovery.get("gmail-attachments")["state"], "discarded")
        called = len(self.source.calls)
        self.assertEqual(self.run_batch("again")["new_proposals"], 0)
        self.assertEqual([query.query for query in self.source.calls[called:]], ["spreadsheet template"])

    def test_light_model_resource_shortage_does_not_destroy_proposals(self):
        class Gate:
            def generate(self, model, prompt, *, schema=None):
                raise ResourcesBusy("Poca RAM.")

        self.assertEqual(self.run_batch(enrich=True, gateway=Gate())["new_proposals"], 3)
        self.assertEqual(self.discovery.get("csv-merge")["report"]["model_analysis"]["state"], "unavailable")

    def test_interrupted_batch_resumes_saved_cases_without_repeating_model_attempt(self):
        class Gate:
            calls = 0

            def generate(self, model, prompt, *, schema=None):
                self.calls += 1
                raise ResourcesBusy("Poca RAM.")

        model = Gate()
        payload = options()
        job = self.store.enqueue(PORTFOLIO, *DISCOVERY, "resume", payload)
        task = {"id": job, "project": PORTFOLIO}
        with self.assertRaises(ResourcesBusy):
            run_discovery(self.discovery, model, task, payload,
                          lambda: self.discovery.check(job, "csv-merge") is not None, self.source)
        self.assertEqual(model.calls, 1)
        result = run_discovery(self.discovery, model, task, payload, lambda: False, self.source)
        self.assertEqual(result["new_proposals"], 3)
        self.assertEqual(model.calls, 1)
        self.assertEqual(sum(call.query == "merge csv" for call in self.source.calls), 1)

    def test_schedules_obey_gaming_and_use_existing_durable_queue(self):
        schedule = ResearchStore(self.store)
        schedule.schedule(PORTFOLIO, options(enrich=False), 24, DISCOVERY)
        with patch("atlas.discovery.PublicSearch", return_value=self.source):
            gaming_flag(True)
            self.assertEqual(execute(self.store, None)["state"], "paused")
            self.assertEqual(self.source.calls, [])
            gaming_flag(False)
            self.assertEqual(execute(self.store, None)["result"]["new_proposals"], 3)
            self.assertEqual(execute(self.store, None)["state"], "idle")
        self.assertEqual(schedule.schedules()[0]["kind"], "discovery")
        self.assertEqual(len(self.store.jobs(PORTFOLIO)), 1)
        with self.assertRaisesRegex(ValueError, "otro flujo"):
            schedule.schedule(PORTFOLIO, {"topic": "un nicho"}, 24)
        with self.assertRaises(ValueError):
            schedule.pause(PORTFOLIO)
        schedule.pause(PORTFOLIO, DISCOVERY)

    def test_economics_invalidates_previous_approval_and_rejection_is_persistent(self):
        self.run_batch()
        original = self.discovery.prepare("csv-merge", "piloto-csv")
        self.discovery.set_economics("csv-merge", {
            "basis": "Hipótesis de prueba, sin observación comercial",
            "unit_revenue": "8.00", "unit_cost": "2", "monthly_fixed": "12",
            "upfront": "24", "validation_units": 3, "scale_units": 6,
        })
        with self.assertRaisesRegex(ValueError, "no coincide"):
            self.discovery.confirm(original["action"]["approval"], original["digest"])
        request = self.discovery.prepare("csv-merge", "piloto-csv")
        order = self.discovery.confirm(request["action"]["approval"], request["digest"])
        self.assertEqual(order["state"], "validation")
        self.assertEqual(self.discovery.get("csv-merge")["state"], "authorized")
        with self.assertRaisesRegex(ValueError, "consumida"):
            self.discovery.confirm(request["action"]["approval"], request["digest"])

        request = self.discovery.prepare("wordpress-restore", "piloto-wp")
        self.discovery.reject("wordpress-restore", "No quiero evaluar afiliación.")
        with self.assertRaisesRegex(ValueError, "descartada"):
            self.discovery.confirm(request["action"]["approval"], request["digest"])
        self.assertEqual(self.discovery.get("wordpress-restore")["state"], "rejected")
        self.assertEqual(self.run_batch("again")["new_proposals"], 0)

    def test_scenarios_do_not_invent_and_compute_only_declared_assumptions(self):
        empty = scenarios("licencia")
        self.assertEqual(empty["scenarios"][0]["revenue_eur"], "0.00")
        self.assertIsNone(empty["scenarios"][0]["operating_eur"])
        self.assertIsNone(empty["scenarios"][1]["revenue_eur"])
        filled = scenarios("licencia", {
            "basis": "Supuestos de prueba",
            "unit_revenue": 8, "unit_cost": 2, "monthly_fixed": 12,
            "upfront": 24, "validation_units": 3, "scale_units": 6,
        })
        self.assertEqual(filled["scenarios"][1]["first_month_eur"], "-18.00")
        self.assertEqual(filled["monthly_break_even_units"], 2)
        with self.assertRaises(ValueError):
            scenarios("licencia", {"unit_revenue": "NaN", "basis": "inválido"})

    def test_adaptive_query_cannot_target_an_arbitrary_host(self):
        row = item("emergent", 'Chrome screen reader extension https://127.0.0.1/')
        lead = emerging(row)
        self.assertEqual(lead.key, "emergente-reader-screen")
        self.assertIsNone(emerging(item("generic", "Difference between a desktop app and an extension")))
        self.assertEqual(lead.alternatives[0].endpoint().split("/")[2], "api.github.com")
        self.assertEqual(url_for("github", "https://github.com.evil.example/repo/name", "stackoverflow"), "")
        self.assertEqual(url_for("stack", "https://stackoverflow.com/questions/100/title", "stackoverflow"),
                         "https://stackoverflow.com/questions/100")
        self.assertEqual(relevant(CATALOG[0], [item("a", "Combine photos"), item("b", "Read a CSV")]), [])
        incidental = item("fixture", "Public data about towns", excerpt="An example shows how to merge CSV files.",
                          kind="alternative", publisher="GitHub") | {"source": "github"}
        self.assertEqual(relevant(CATALOG[0], [incidental]), [])

    def test_public_api_parser_uses_dates_urls_and_rate_backoff(self):
        query = Search("stack", "merge csv")
        body = json.dumps({"backoff": 60, "items": [
            {"title": "Merge CSV", "link": "https://stackoverflow.com/questions/100/title",
             "creation_date": 1730000000},
            {"title": "Closed duplicate", "link": "https://stackoverflow.com/questions/101/title",
             "closed_date": 1730000001},
        ]}).encode()
        client = PublicSearch()
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.getheader.return_value = "gzip"
        response.read.return_value = gzip.compress(body)
        with patch("atlas.discovery_sources.HTTPSConnection") as connector:
            connector.return_value.getresponse.return_value = response
            found, receipt = client.lookup(query)
            second, blocked = client.lookup(query)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["url"], "https://stackoverflow.com/questions/100")
        self.assertEqual(len(receipt["sha256"]), 64)
        self.assertEqual(second, [])
        self.assertIn("backoff", blocked["error"])


if __name__ == "__main__":
    unittest.main()

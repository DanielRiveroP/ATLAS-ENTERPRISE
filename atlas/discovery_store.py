"""SQLite checkpoints, durable proposals and the future notification boundary."""

from dataclasses import dataclass
import json
from time import time
from typing import Protocol

from .discovery_economics import scenarios
from .research_store import ResearchStore, fingerprint
from .store import Store, encode

PORTFOLIO = "business-discovery"


@dataclass(frozen=True)
class ProposalCard:
    key: str
    opportunity: str
    title: str
    family: str
    version: str
    score: int


class ProposalInbox(Protocol):
    """Local application boundary. Remote callers will need an authenticated transport."""

    def pending(self) -> list[ProposalCard]: ...
    def prepare(self, key: str, target: str) -> dict: ...
    def confirm(self, request: str, digest: str) -> dict: ...


class DiscoveryStore:
    def __init__(self, store: Store):
        self.store = store
        self.research = ResearchStore(store)

    def begin(self, job: str) -> None:
        with self.store.transaction() as db:
            db.execute("INSERT OR IGNORE INTO research_runs VALUES (?, '[]', '[]', NULL)", (job,))

    def ordinal(self, job: str) -> int:
        rows = self.store.queries(
            """SELECT COUNT(*) AS ordinal FROM jobs prior
               WHERE prior.kind='discovery' AND prior.rowid < (SELECT rowid FROM jobs WHERE id=?)""", (job,),
        )
        return rows[0]["ordinal"]

    def cached(self, endpoint: str) -> tuple[list[dict], dict] | None:
        rows = self.store.queries("SELECT * FROM discovery_fetches WHERE url=? AND valid_until>?",
                                  (endpoint, int(time())))
        if not rows:
            return None
        return json.loads(rows[0]["evidence"]), json.loads(rows[0]["receipt"]) | {"cached": True}

    def cache(self, endpoint: str, records: list[dict], receipt: dict) -> None:
        ttl = 7200 if "error" in receipt else 43200
        with self.store.transaction() as db:
            db.execute(
                """INSERT INTO discovery_fetches VALUES (?,?,?,?) ON CONFLICT(url) DO UPDATE SET
                   valid_until=excluded.valid_until, evidence=excluded.evidence, receipt=excluded.receipt""",
                (endpoint, int(time()) + ttl, json.dumps(records, ensure_ascii=False), encode(receipt)),
            )

    def check(self, job: str, key: str) -> dict | None:
        rows = self.store.queries("SELECT record FROM discovery_checks WHERE job_id=? AND key=?", (job, key))
        return json.loads(rows[0]["record"]) if rows else None

    def model_attempted(self, job: str) -> bool:
        rows = self.store.queries("SELECT record FROM discovery_checks WHERE job_id=?", (job,))
        return any(json.loads(row["record"]).get("model_attempted", False) for row in rows)

    def skip(self, job: str, key: str) -> dict | None:
        done = self.check(job, key)
        if done is not None:
            return done
        rows = self.store.queries(
            """SELECT state,record FROM discovery_candidates WHERE key=?
               AND (next_review IS NULL OR next_review>?)""", (key, int(time())),
        )
        return self.record_check(job, key, {
            "key": key, "state": "known", "previous_state": rows[0]["state"],
            "reason": json.loads(rows[0]["record"]).get("reason"),
        }) if rows else None

    def record_check(self, job: str, key: str, summary: dict) -> dict:
        with self.store.transaction() as db:
            db.execute("INSERT OR IGNORE INTO discovery_checks VALUES (?,?,?)", (job, key, encode(summary)))
        return summary

    def save(self, job: str, key: str, family: str, state: str, report: dict) -> dict:
        next_review = None
        opportunity = None
        if state == "pending":
            opportunity = fingerprint({"workflow": "discovery", "key": key})[:32]
        else:
            next_review = int(time()) + (7200 if state == "unavailable" else 14 * 86400)
        model_attempted = report.get("model_analysis", {}).get("state") in {"hypothesis", "unavailable"}
        summary = {"key": key, "family": family, "state": state, "opportunity": opportunity,
                   "reason": report.get("reason"), "model_attempted": model_attempted}
        with self.store.transaction() as db:
            if opportunity is not None:
                report["id"] = opportunity
                db.execute(
                    "INSERT INTO research_opportunities VALUES (?,?,?,?,?,?)",
                    (opportunity, PORTFOLIO, job, report["score"], "discovery", encode(report)),
                )
            db.execute(
                """INSERT INTO discovery_candidates VALUES (?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET
                   state=excluded.state, next_review=excluded.next_review, record=excluded.record,
                   opportunity=excluded.opportunity, job_id=excluded.job_id""",
                (key, family, state, next_review, encode(report), opportunity, job),
            )
            db.execute("INSERT INTO discovery_checks VALUES (?,?,?)", (job, key, encode(summary)))
            self.store.event(db, "worker", f"discovery.{state}", key)
        return summary

    def cases(self) -> list[dict]:
        rows = self.store.queries(
            """SELECT candidate.*, project.slug FROM discovery_candidates candidate
               LEFT JOIN business_projects project ON project.opportunity=candidate.opportunity
               ORDER BY candidate.rowid DESC""",
        )
        for row in rows:
            row["report"] = json.loads(row.pop("record"))
            if row["slug"] is not None:
                row["state"] = "authorized"
        return rows

    def get(self, key: str) -> dict:
        match = next((row for row in self.cases() if row["key"] == key), None)
        if match is None:
            raise ValueError("Caso de descubrimiento inexistente.")
        return match

    def pending(self) -> list[ProposalCard]:
        cards = [ProposalCard(row["key"], row["opportunity"], row["report"]["title"], row["family"],
                              fingerprint(row["report"]), row["report"]["score"])
                 for row in self.cases() if row["state"] == "pending"]
        return sorted(cards, key=lambda card: (-card.score, card.key))

    def prepare(self, key: str, target: str) -> dict:
        card = self.get(key)
        if card["state"] != "pending":
            raise ValueError("La oportunidad no está pendiente de autorización.")
        return self.research.propose_project(card["opportunity"], target)

    def confirm(self, request: str, digest: str) -> dict:
        rows = self.store.queries(
            """SELECT 1 FROM research_approvals approval JOIN discovery_candidates candidate
               ON approval.opportunity=candidate.opportunity WHERE approval.id=?""", (request,),
        )
        if not rows:
            raise ValueError("La autorización no pertenece a Business Discovery.")
        return self.research.approve_project(request, digest)

    def reject(self, key: str, reason: str) -> None:
        with self.store.transaction() as db:
            row = db.execute(
                """SELECT candidate.* FROM discovery_candidates candidate
                   LEFT JOIN business_projects project ON project.opportunity=candidate.opportunity
                   WHERE candidate.key=? AND candidate.state='pending' AND project.slug IS NULL""", (key,),
            ).fetchone()
            if row is None:
                raise ValueError("Solo se pueden descartar propuestas pendientes.")
            amended = json.loads(row["record"]) | {"reason": reason}
            db.execute("UPDATE discovery_candidates SET state='rejected', record=? WHERE key=?", (encode(amended), key))
            self.store.event(db, "owner", "discovery.rejected", key)

    def set_economics(self, key: str, inputs: dict) -> dict:
        with self.store.transaction() as db:
            row = db.execute(
                """SELECT candidate.* FROM discovery_candidates candidate
                   LEFT JOIN business_projects project ON project.opportunity=candidate.opportunity
                   WHERE candidate.key=? AND candidate.state='pending' AND project.slug IS NULL""", (key,),
            ).fetchone()
            if row is None:
                raise ValueError("Solo se pueden editar estimaciones de una propuesta pendiente.")
            report = json.loads(row["record"])
            report["economics"] = scenarios(report["economics"]["unit"], inputs)
            body = encode(report)
            db.execute("UPDATE discovery_candidates SET record=? WHERE key=?", (body, key))
            db.execute("UPDATE research_opportunities SET report=? WHERE id=?", (body, row["opportunity"]))
            self.store.event(db, "owner", "discovery.assumptions_changed", key)
        return report["economics"]

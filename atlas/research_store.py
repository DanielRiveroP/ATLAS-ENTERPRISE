"""Durable schedules, research snapshots, ranking, and owner approvals."""

from hashlib import sha256
from hmac import compare_digest
import json
from time import time
from uuid import uuid4

from .store import Store, encode

RESEARCH = ("research", 1)
DISCOVERY = ("discovery", 1)


def fingerprint(value: dict) -> str:
    return sha256(encode(value).encode("utf-8")).hexdigest()


class ResearchStore:
    def __init__(self, store: Store):
        self.store = store

    def schedule(self, project: str, payload: dict, hours: int, workflow=RESEARCH) -> dict:
        if not 1 <= hours <= 168:
            raise ValueError("El intervalo debe estar entre una hora y una semana.")
        now = int(time())
        with self.store.transaction() as db:
            current = db.execute("SELECT kind FROM research_schedules WHERE project=?", (project,)).fetchone()
            if current is not None and current["kind"] != workflow[0]:
                raise ValueError("Ya existe un programa de otro flujo para ese proyecto.")
            db.execute(
                """INSERT INTO research_schedules (project,payload,interval_seconds,next_due,enabled,kind)
                   VALUES (?,?,?,?,1,?)
                   ON CONFLICT(project) DO UPDATE SET payload=excluded.payload,
                   interval_seconds=excluded.interval_seconds, next_due=excluded.next_due,
                   enabled=1, kind=excluded.kind""",
                (project, encode(payload), hours * 3600, now, workflow[0]),
            )
            self.store.event(db, "owner", "research.scheduled", project)
        return {"project": project, "interval_hours": hours, "next_due_utc_epoch": now}

    def pause(self, project: str, workflow=RESEARCH) -> None:
        with self.store.transaction() as db:
            if not db.execute(
                "UPDATE research_schedules SET enabled=0 WHERE project=? AND kind=?", (project, workflow[0]),
            ).rowcount:
                raise ValueError("No existe un programa para ese proyecto.")
            self.store.event(db, "owner", "research.schedule_paused", project)

    def schedules(self) -> list[dict]:
        rows = self.store.queries("SELECT * FROM research_schedules ORDER BY project")
        for row in rows:
            row["payload"] = json.loads(row["payload"])
        return rows

    def dispatch_due(self, now: int | None = None) -> None:
        now = int(time()) if now is None else now
        with self.store.transaction() as db:
            due_rows = db.execute(
                "SELECT * FROM research_schedules WHERE enabled=1 AND next_due<=? ORDER BY next_due",
                (now,),
            ).fetchall()
            for row in due_rows:
                project, due, interval = row["project"], row["next_due"], row["interval_seconds"]
                outstanding = db.execute(
                    """SELECT 1 FROM jobs WHERE project=? AND kind=?
                       AND state IN ('queued','running') LIMIT 1""", (project, row["kind"]),
                ).fetchone()
                if not outstanding:
                    self.store.enqueue_in(db, project, row["kind"], 1, f"schedule:{row['kind']}:{due}",
                                          json.loads(row["payload"]), actor="scheduler")
                next_due = due + ((now - due) // interval + 1) * interval
                db.execute("UPDATE research_schedules SET next_due=? WHERE project=?", (next_due, project))

    def run(self, job: str) -> dict | None:
        rows = self.store.queries("SELECT * FROM research_runs WHERE job_id=?", (job,))
        if not rows:
            return None
        row = rows[0]
        for key in ("signals", "sources", "result"):
            if row[key] is not None:
                row[key] = json.loads(row[key])
        return row

    def save_snapshot(self, job: str, evidence: list[dict], sources: list[dict]) -> None:
        signals = []
        with self.store.transaction() as db:
            for item in evidence:
                db.execute("INSERT OR IGNORE INTO research_evidence VALUES (?,?)", (item["id"], encode(item)))
                signals.append({key: item[key] for key in (
                    "id", "source", "kind", "feed_url", "matched_terms", "fetched", "feed_sha256",
                )})
            db.execute("INSERT INTO research_runs VALUES (?,?,?,NULL)",
                       (job, json.dumps(signals, ensure_ascii=False), json.dumps(sources, ensure_ascii=False)))
            self.store.event(db, "worker", "research.snapshot", job)

    def evidence(self, signals: list[dict]) -> list[dict]:
        if not signals:
            return []
        keys = [signal["id"] for signal in signals]
        marks = ",".join("?" for _ in keys)
        rows = self.store.queries(f"SELECT * FROM research_evidence WHERE id IN ({marks})", keys)
        records = {row["id"]: json.loads(row["record"]) for row in rows}
        return [records[signal["id"]] | signal for signal in signals]

    def known(self, opportunity: str) -> bool:
        return bool(self.store.queries("SELECT 1 FROM research_opportunities WHERE id=?", (opportunity,)))

    def finish(self, job: str, project: str, result: dict, opportunity: dict | None = None) -> None:
        with self.store.transaction() as db:
            if opportunity is not None:
                db.execute(
                    "INSERT OR IGNORE INTO research_opportunities VALUES (?,?,?,?,?,?)",
                    (opportunity["id"], project, job, opportunity["score"],
                     opportunity["classification"], encode(opportunity)),
                )
            db.execute("UPDATE research_runs SET result=? WHERE job_id=?", (encode(result), job))
            self.store.event(db, "worker", f"research.{result['state']}", job)

    def ranking(self, project: str) -> list[dict]:
        rows = self.store.queries(
            """SELECT id,score,classification,report FROM research_opportunities WHERE project=?
               ORDER BY score DESC, rowid DESC LIMIT 50""", (project,),
        )
        return [{**row, "report": json.loads(row["report"])} for row in rows]

    def propose_project(self, opportunity: str, target: str) -> dict:
        request = uuid4().hex
        expires = int(time()) + 900
        with self.store.transaction() as db:
            row = db.execute("SELECT report FROM research_opportunities WHERE id=?", (opportunity,)).fetchone()
            if row is None:
                raise ValueError("Oportunidad inexistente.")
            if self._rejected(db, opportunity):
                raise ValueError("La oportunidad fue descartada por el propietario.")
            action = {
                "operation": "project.start_private_validation", "opportunity": opportunity,
                "report_sha256": fingerprint(json.loads(row["report"])), "target": target,
                "external_cost_eur": 0, "approval": request, "expires_utc_epoch": expires,
            }
            digest = fingerprint(action)
            db.execute("INSERT INTO research_approvals VALUES (?,?,?,?,?,NULL)",
                       (request, opportunity, encode(action), digest, expires))
            self.store.event(db, "owner", "project.approval_requested", request)
        return {"action": action, "digest": digest}

    def approve_project(self, request: str, digest: str) -> dict:
        with self.store.transaction() as db:
            now = int(time())
            row = db.execute(
                """SELECT approval.*, opportunity.report FROM research_approvals approval
                   JOIN research_opportunities opportunity ON approval.opportunity=opportunity.id
                   WHERE approval.id=?""", (request,),
            ).fetchone()
            if not row or row["used"] is not None or row["expires"] <= now:
                raise ValueError("Autorización inexistente, caducada o ya consumida.")
            if self._rejected(db, row["opportunity"]):
                raise ValueError("La oportunidad fue descartada por el propietario.")
            action = json.loads(row["action"])
            if (
                not digest.isascii() or not compare_digest(row["digest"], digest)
                or not compare_digest(digest, fingerprint(action))
                or action["operation"] != "project.start_private_validation"
                or action["external_cost_eur"] != 0
                or action["opportunity"] != row["opportunity"] or action["approval"] != request
                or action["expires_utc_epoch"] != row["expires"]
                or action["report_sha256"] != fingerprint(json.loads(row["report"]))
            ):
                raise ValueError("La autorización no coincide con la acción o la ficha exacta.")
            db.execute("INSERT INTO business_projects VALUES (?,?,?,?)",
                       (action["target"], row["opportunity"], request, now))
            db.execute("UPDATE research_approvals SET used=? WHERE id=?", (now, request))
            self.store.event(db, "owner", "project.private_validation_started", action["target"])
        return {"project": action["target"], "opportunity": row["opportunity"], "state": "validation"}

    @staticmethod
    def _rejected(db, opportunity: str) -> bool:
        return db.execute(
            "SELECT 1 FROM discovery_candidates WHERE opportunity=? AND state='rejected'", (opportunity,),
        ).fetchone() is not None

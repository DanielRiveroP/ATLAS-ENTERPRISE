"""SQLite state for a single-owner ATLAS installation."""

from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
from time import time
from uuid import uuid4

SCHEMA = (
    """CREATE TABLE jobs (
        id TEXT PRIMARY KEY, project TEXT NOT NULL, kind TEXT NOT NULL, version INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('queued','running','done','failed')),
        request_key TEXT NOT NULL, payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        result TEXT, error TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(project, request_key)
    )""",
    """CREATE TABLE audit (
        id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        actor TEXT NOT NULL, event TEXT NOT NULL, target TEXT NOT NULL
    )""",
    """CREATE TABLE memory (
        id TEXT PRIMARY KEY, project TEXT NOT NULL, text TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "INSERT INTO settings VALUES ('gaming', 'off')",
)

RESEARCH_SCHEMA = (
    """CREATE TABLE research_schedules (
        project TEXT PRIMARY KEY, payload TEXT NOT NULL, interval_seconds INTEGER NOT NULL,
        next_due INTEGER NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
    )""",
    """CREATE TABLE research_evidence (
        id TEXT PRIMARY KEY, record TEXT NOT NULL
    )""",
    """CREATE TABLE research_runs (
        job_id TEXT PRIMARY KEY REFERENCES jobs(id), signals TEXT NOT NULL,
        sources TEXT NOT NULL, result TEXT
    )""",
    """CREATE TABLE research_opportunities (
        id TEXT PRIMARY KEY, project TEXT NOT NULL, job_id TEXT NOT NULL REFERENCES research_runs(job_id),
        score INTEGER NOT NULL, classification TEXT NOT NULL, report TEXT NOT NULL
    )""",
    """CREATE TABLE research_approvals (
        id TEXT PRIMARY KEY, opportunity TEXT NOT NULL REFERENCES research_opportunities(id),
        action TEXT NOT NULL, digest TEXT NOT NULL, expires INTEGER NOT NULL, used INTEGER
    )""",
    """CREATE TABLE business_projects (
        slug TEXT PRIMARY KEY, opportunity TEXT NOT NULL UNIQUE REFERENCES research_opportunities(id),
        approval TEXT NOT NULL UNIQUE REFERENCES research_approvals(id), opened INTEGER NOT NULL
    )""",
)

DISCOVERY_SCHEMA = (
    "ALTER TABLE research_schedules ADD COLUMN kind TEXT NOT NULL DEFAULT 'research'",
    """CREATE TABLE discovery_candidates (
        key TEXT PRIMARY KEY, family TEXT NOT NULL, state TEXT NOT NULL
            CHECK (state IN ('pending','discarded','unavailable','rejected')),
        next_review INTEGER, record TEXT NOT NULL, opportunity TEXT UNIQUE REFERENCES research_opportunities(id),
        job_id TEXT NOT NULL REFERENCES research_runs(job_id)
    )""",
    """CREATE TABLE discovery_checks (
        job_id TEXT NOT NULL REFERENCES research_runs(job_id), key TEXT NOT NULL,
        record TEXT NOT NULL, PRIMARY KEY (job_id,key)
    )""",
    """CREATE TABLE discovery_fetches (
        url TEXT PRIMARY KEY, valid_until INTEGER NOT NULL, evidence TEXT NOT NULL, receipt TEXT NOT NULL
    )""",
)


def encode(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class Store:
    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path = data_dir / "atlas.sqlite3"
        with closing(self.connect()) as db:
            if db.execute("PRAGMA journal_mode = DELETE").fetchone()[0] != "delete":
                raise RuntimeError("SQLite no pudo activar el diario transaccional DELETE.")
        with self.transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in SCHEMA:
                    db.execute(statement)
                version = 1
            if version == 1:
                for statement in RESEARCH_SCHEMA:
                    db.execute(statement)
                version = 2
            if version == 2:
                db.execute("ALTER TABLE jobs ADD COLUMN not_before INTEGER NOT NULL DEFAULT 0")
                version = 3
            if version == 3:
                for statement in DISCOVERY_SCHEMA:
                    db.execute(statement)
                db.execute("PRAGMA user_version = 4")
            elif version != 4:
                raise RuntimeError(f"Versión de esquema no compatible: {version}.")

    def connect(self) -> sqlite3.Connection:
        if sqlite3.sqlite_version_info < (3, 37):
            raise RuntimeError("ATLAS requiere SQLite 3.37 o superior.")
        db = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def event(db, actor, event, target):
        db.execute(
            "INSERT INTO audit (actor,event,target) VALUES (?,?,?)", (actor, event, target)
        )

    def enqueue(self, project: str, kind: str, version: int, key: str, payload: dict) -> str:
        with self.transaction() as db:
            return self.enqueue_in(db, project, kind, version, key, payload, actor="owner")

    def enqueue_in(self, db, project, kind, version, key, payload, *, actor: str) -> str:
        encoded = encode(payload)
        prior = db.execute(
            "SELECT id,kind,version,payload FROM jobs WHERE project=? AND request_key=?",
            (project, key),
        ).fetchone()
        if prior:
            if (prior["kind"], prior["version"], prior["payload"]) != (kind, version, encoded):
                raise ValueError("La clave ya identifica una tarea con otros datos.")
            return prior["id"]
        job_id = uuid4().hex
        db.execute(
            """INSERT INTO jobs (id,project,kind,version,state,request_key,payload)
               VALUES (?,?,?,?,'queued',?,?)""",
            (job_id, project, kind, version, key, encoded),
        )
        self.event(db, actor, "job.queued", job_id)
        return job_id

    def claim(self, replayable: set[tuple[str, int]]) -> dict | None:
        # The runtime's exclusive lock proves no previous worker is still running.
        with self.transaction() as db:
            if db.execute("SELECT value FROM settings WHERE key='gaming'").fetchone()[0] == "on":
                return None
            for row in db.execute("SELECT id,kind,version,attempts FROM jobs WHERE state='running'").fetchall():
                retry = (row["kind"], row["version"]) in replayable and row["attempts"] < 2
                state = "queued" if retry else "failed"
                db.execute(
                    "UPDATE jobs SET state=?, error=? WHERE id=?",
                    (state, "Trabajo interrumpido." if not retry else None, row["id"]),
                )
                self.event(db, "worker", "job.requeued" if retry else "job.failed", row["id"])
            row = db.execute(
                "SELECT * FROM jobs WHERE state='queued' AND not_before<=? ORDER BY rowid LIMIT 1",
                (int(time()),),
            ).fetchone()
            if row is None:
                return None
            db.execute("UPDATE jobs SET state='running', attempts=attempts+1 WHERE id=?", (row["id"],))
            self.event(db, "worker", "job.running", row["id"])
            return dict(row)

    def defer(self, job_id: str, reason: str) -> None:
        with self.transaction() as db:
            updated = db.execute(
                """UPDATE jobs SET state='queued', attempts=attempts-1, not_before=?, error=?
                   WHERE id=? AND state='running'""",
                (int(time()) + 30, reason, job_id),
            )
            if updated.rowcount != 1:
                raise RuntimeError("La tarea no está en ejecución.")
            self.event(db, "worker", "job.resources_deferred", job_id)

    def follow_profile(self, project: str) -> dict:
        with self.transaction() as db:
            jobs = db.execute(
                """SELECT id,payload FROM jobs WHERE project=? AND kind IN ('generate','research','discovery')
                   AND version=1 AND state IN ('queued','running')""", (project,),
            ).fetchall()
            schedules = db.execute(
                "SELECT payload FROM research_schedules WHERE project=?", (project,),
            ).fetchall()
            db.executemany("UPDATE jobs SET payload=?, not_before=0 WHERE id=?", (
                (encode(json.loads(job["payload"]) | {"model": None}), job["id"]) for job in jobs
            ))
            db.executemany("UPDATE research_schedules SET payload=? WHERE project=?", (
                (encode(json.loads(schedule["payload"]) | {"model": None}), project) for schedule in schedules
            ))
            self.event(db, "owner", "model.profile_selected", project)
        return {"project": project, "affected_jobs": len(jobs), "affected_schedules": len(schedules)}

    def finish(self, job_id: str, *, result: dict | None = None, error: str | None = None) -> None:
        if (result is None) == (error is None):
            raise ValueError("El cierre requiere un resultado o un error.")
        state = "done" if error is None else "failed"
        with self.transaction() as db:
            updated = db.execute(
                "UPDATE jobs SET state=?,result=?,error=? WHERE id=? AND state='running'",
                (state, encode(result) if result is not None else None, error, job_id),
            ).rowcount
            if updated != 1:
                raise RuntimeError("La tarea no está en ejecución.")
            self.event(db, "worker", f"job.{state}", job_id)

    def queries(self, sql: str, args=()) -> list[dict]:
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(sql, args)]

    def jobs(self, project: str) -> list[dict]:
        rows = self.queries(
            "SELECT * FROM jobs WHERE project=? ORDER BY rowid DESC LIMIT 100", (project,)
        )
        for row in rows:
            row["payload"] = json.loads(row["payload"])
            if row["result"] is not None:
                row["result"] = json.loads(row["result"])
        return rows

    def remember(self, project: str, text: str) -> str:
        key = uuid4().hex
        with self.transaction() as db:
            db.execute("INSERT INTO memory (id,project,text) VALUES (?,?,?)", (key, project, text))
            self.event(db, "owner", "memory.saved", key)
        return key

    def memories(self, project: str) -> list[dict]:
        return self.queries(
            "SELECT * FROM memory WHERE project=? ORDER BY rowid DESC LIMIT 100", (project,)
        )

    def gaming(self, enabled: bool | None = None) -> bool:
        with self.transaction() as db:
            value = db.execute("SELECT value FROM settings WHERE key='gaming'").fetchone()[0]
            if enabled is None:
                return value == "on"
            requested = "on" if enabled else "off"
            if requested != value:
                db.execute("UPDATE settings SET value=? WHERE key='gaming'", (requested,))
                self.event(db, "owner", f"gaming.{requested}", "local")
            return enabled

    def backup(self, target: Path) -> None:
        # Reserve the destination atomically. Never overwrite another database.
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with closing(self.connect()) as source, closing(sqlite3.connect(target)) as destination:
                source.backup(destination)
                if destination.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("La copia SQLite no superó la comprobación de integridad.")
        except BaseException:
            target.unlink()
            raise

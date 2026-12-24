"""SQLite case archive, separate live service sessions and append-only response log."""
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .domain import digest, now


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS cases (
                    number INTEGER PRIMARY KEY, id TEXT UNIQUE, report TEXT, checksum TEXT);
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, active INTEGER, expires REAL);
                CREATE TABLE IF NOT EXISTS responses (
                    case_id TEXT UNIQUE, entry TEXT);
                CREATE TABLE IF NOT EXISTS challenges (
                    case_id TEXT PRIMARY KEY, nonce TEXT, expires REAL);
                CREATE TABLE IF NOT EXISTS worklog (
                    case_id TEXT, revision INTEGER, state TEXT, entry TEXT,
                    PRIMARY KEY (case_id,revision));
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def register(self, session):
        with self.connection() as db:
            db.execute("INSERT INTO sessions VALUES (?, 1, ?)", (session, time.time() + 3600))

    def save(self, report):
        with self.connection() as db:
            db.execute("INSERT INTO cases (id,report,checksum) VALUES (?,?,?)",
                       (report["alert"]["id"], json.dumps(report, ensure_ascii=False), digest(report)))

    @staticmethod
    def _report(row):
        if not row:
            raise KeyError("Case not found")
        data = json.loads(row["report"])
        if digest(data) != row["checksum"]:
            raise ValueError("Нарушена целостность отчёта")
        data.update(number=row["number"], checksum=row["checksum"])
        return data

    def list(self):
        with self.connection() as db:
            rows = db.execute("""
                SELECT number, id, json_extract(report,'$.title') AS title,
                       json_extract(report,'$.alert.rule') AS rule,
                       json_extract(report,'$.alert.node') AS node,
                       json_extract(report,'$.alert.occurred_at') AS at,
                       json_extract(report,'$.verdict') AS verdict,
                       json_extract(report,'$.severity') AS severity,
                       json_extract(report,'$.reason') AS reason,
                       json_extract(report,'$.actions[0]') AS recommendation,
                       json_extract(report,'$.elapsed_ms') AS elapsed_ms,
                       json_extract(report,'$.model.state') AS model,
                       json_array_length(report,'$.observations') AS checks,
                       json_array_length(report,'$.gaps') AS gaps,
                       EXISTS(SELECT 1 FROM responses WHERE case_id=cases.id) AS responded,
                       coalesce((SELECT state FROM worklog WHERE case_id=cases.id
                                 ORDER BY revision DESC LIMIT 1), 'new') AS state
                FROM cases ORDER BY number DESC LIMIT 200
            """)
            return [dict(row) for row in rows]

    def get(self, case_id):
        with self.connection() as db:
            data = self._report(db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone())
            row = db.execute("SELECT entry FROM responses WHERE case_id=?", (case_id,)).fetchone()
            data["response"] = json.loads(row["entry"]) if row else None
            data["worklog"] = [json.loads(r["entry"]) for r in db.execute(
                "SELECT entry FROM worklog WHERE case_id=? ORDER BY revision", (case_id,))]
            data["state"] = data["worklog"][-1]["state"] if data["worklog"] else "new"
            data["session_active"] = bool(db.execute(
                "SELECT 1 FROM sessions WHERE id=? AND active=1 AND expires>?",
                (data["alert"]["session"], time.time())).fetchone())
            return data

    def update(self, case_id, change):
        labels = {"working":"В работе","escalated":"Передано специалисту","closed":"Закрыто"}
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._report(db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone())
            revision = db.execute("SELECT count(*) FROM worklog WHERE case_id=?", (case_id,)).fetchone()[0]
            if change.revision != revision:
                raise ValueError("Дело уже обновилось. Откройте его ещё раз.")
            if change.state == "closed" and not change.note.strip():
                raise ValueError("Для закрытия дела укажите причину")
            entry = dict(at=now(), title=labels[change.state], kind="analyst", actor="local_analyst",
                         revision=revision+1, note=change.note.strip(), state=change.state)
            db.execute("INSERT INTO worklog VALUES (?,?,?,?)",
                       (case_id, revision+1, change.state, json.dumps(entry)))
        return self.get(case_id)

    def reports(self, case_id=None):
        if case_id is not None:
            return [self.get(case_id)]
        with self.connection() as db:
            return [self._report(row) for row in db.execute(
                "SELECT * FROM cases ORDER BY number DESC LIMIT 100")]

    def challenge(self, case_id):
        data = self.get(case_id)
        if data["verdict"] != "attack" or not data["session_active"]:
            raise ValueError("Для этого дела отзыв сессии недоступен")
        nonce = secrets.token_urlsafe(24)
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO challenges VALUES (?,?,?)",
                       (case_id, nonce, time.time() + 90))
        return dict(nonce=nonce, action="revoke_session", session=data["alert"]["session"],
                    node=data["alert"]["node"])

    def revoke(self, case_id, token):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            data = self._report(db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone())
            match = db.execute("DELETE FROM challenges WHERE case_id=? AND nonce=? AND expires>?",
                               (case_id, token, time.time())).rowcount
            if match != 1 or data["verdict"] != "attack":
                raise ValueError("Подтверждение недействительно или истекло")
            session = data["alert"]["session"]
            changed = db.execute("UPDATE sessions SET active=0 WHERE id=? AND active=1 AND expires>?",
                                 (session, time.time())).rowcount
            if changed != 1:
                raise ValueError("Сессия уже неактивна")
            event = dict(seq=len(data["trace"]) + 1, at=now(), kind="response", actor="local_analyst",
                         action="revoke_session", approved=True, case_id=case_id, session=session,
                         title="Аналитик подтвердил отзыв тестовой сессии")
            db.execute("INSERT INTO responses VALUES (?,?)", (case_id, json.dumps(event)))
        return self.get(case_id)

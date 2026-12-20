"""One-user workspace. Hold a transaction only during actual storage operations."""

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def bundled(name: str) -> list[dict]:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def encode(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"))


class Store:
    def __init__(self):
        self.pg = os.getenv("DATABASE_URL")
        self.path = Path(os.getenv("SQLITE_PATH", "horizon.sqlite3"))
        if not self.pg:
            self.path.parent.mkdir(exist_ok=True, parents=True)

    @contextmanager
    def transaction(self):
        if self.pg:
            import psycopg

            conn = psycopg.connect(self.pg, connect_timeout=5)
        else:
            conn = sqlite3.connect(self.path, timeout=10)
        try:
            with conn:

                def execute(sql, args=()):
                    return conn.execute(
                        sql.replace("?", "%s") if self.pg else sql, args
                    )

                yield execute
        finally:
            conn.close()

    def initialize(self) -> list[dict]:
        with self.transaction() as run:
            run("""CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY, metadata TEXT NOT NULL, original BYTEA NOT NULL)""")
            run("""CREATE TABLE IF NOT EXISTS answers (
                id TEXT PRIMARY KEY, created TEXT NOT NULL, payload TEXT NOT NULL,
                vote INTEGER NOT NULL DEFAULT 0 CHECK (vote IN (-1,0,1)))""")
            run("CREATE INDEX IF NOT EXISTS answers_time ON answers(created DESC)")
            for doc in bundled("corpus"):
                raw = (DATA / "originals" / doc["file"]).read_bytes()
                run(
                    """INSERT INTO documents(id,metadata,original) VALUES(?,?,?)
                    ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata, original=excluded.original""",
                    (doc["id"], encode(doc), raw),
                )
            return [
                json.loads(row[0])
                for row in run("SELECT metadata FROM documents ORDER BY id")
            ]

    def add(self, doc: dict, raw: bytes) -> bool:
        with self.transaction() as run:
            return bool(
                run(
                    """INSERT INTO documents(id,metadata,original) VALUES(?,?,?)
                ON CONFLICT(id) DO NOTHING""",
                    (doc["id"], encode(doc), raw),
                ).rowcount
            )

    def original(self, doc_id: str) -> bytes | None:
        with self.transaction() as run:
            row = run("SELECT original FROM documents WHERE id=?", (doc_id,)).fetchone()
            return bytes(row[0]) if row else None

    def save(self, answer: dict) -> None:
        with self.transaction() as run:
            run(
                "INSERT INTO answers(id,created,payload) VALUES(?,?,?)",
                (answer["id"], answer["created"], encode(answer)),
            )

    def history(self) -> list[dict]:
        with self.transaction() as run:
            return [
                dict(json.loads(payload), vote=vote)
                for payload, vote in run(
                    "SELECT payload,vote FROM answers ORDER BY created DESC LIMIT 100"
                )
            ]

    def feedback(self, answer_id: str, vote: int) -> bool:
        with self.transaction() as run:
            return bool(
                run("UPDATE answers SET vote=? WHERE id=?", (vote, answer_id)).rowcount
            )

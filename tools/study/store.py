"""Private, local synthetic study. No reader or export is exposed over HTTP."""

import hashlib
import json
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

DAYS = 30
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, credential TEXT UNIQUE NOT NULL, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
    id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE,
    digest TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(session, digest)
);
CREATE TABLE IF NOT EXISTS actions (
    id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE,
    kind TEXT NOT NULL, version TEXT NOT NULL REFERENCES versions ON DELETE CASCADE,
    linked_case TEXT REFERENCES actions ON DELETE CASCADE,
    context TEXT NOT NULL, result TEXT
);
CREATE TABLE IF NOT EXISTS events (
    screening TEXT NOT NULL REFERENCES actions ON DELETE CASCADE, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS boundaries (
    version TEXT PRIMARY KEY REFERENCES versions ON DELETE CASCADE, data TEXT NOT NULL
);
"""


def encode(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def identifier():
    return str(uuid.uuid4())


class Store:
    def __init__(self, directory):
        root = Path(directory).resolve()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if root.stat().st_mode & 0o077:
            raise ValueError("Use a private study directory (mode 0700)")
        self.path = root / "synthetic.sqlite"
        self.path.touch(mode=0o600, exist_ok=True)
        with self.open() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def open(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            db.close()

    def enrol(self):
        code = secrets.token_urlsafe(24)
        with self.open() as db:
            db.execute(
                "INSERT INTO sessions VALUES (?,?,?)",
                (identifier(), digest(code), int(time.time()) + DAYS * 86400),
            )
        return code

    def withdraw(self, code):
        with self.open() as db:
            return db.execute(
                "DELETE FROM sessions WHERE credential=?", (digest(code),)
            ).rowcount

    def purge(self):
        with self.open() as db:
            return db.execute(
                "DELETE FROM sessions WHERE expires<=?", (time.time(),)
            ).rowcount

    @staticmethod
    def session(db, code):
        row = db.execute(
            "SELECT id FROM sessions WHERE credential=? AND expires>?",
            (digest(code), time.time()),
        ).fetchone()
        if not row:
            raise ValueError("Inactive session")
        return row[0]

    def start(self, code, action_id, kind, linked_case, data, context):
        with self.open() as db:
            session = self.session(db, code)
            if (
                linked_case
                and not db.execute(
                    "SELECT 1 FROM actions WHERE session=? AND id=? AND kind='screening'",
                    (session, linked_case),
                ).fetchone()
            ):
                linked_case = None
            if data["map"] == "custom":
                # The same custom boundary must not be a join key across sessions.
                data = dict(data, map_version=digest(session + data["map_version"]))
            body = encode(data)
            key = digest(body)
            db.execute(
                "INSERT OR IGNORE INTO versions VALUES (?,?,?,?)",
                (identifier(), session, key, body),
            )
            version = db.execute(
                "SELECT id FROM versions WHERE session=? AND digest=?", (session, key)
            ).fetchone()[0]
            db.execute(
                "INSERT INTO actions VALUES (?,?,?,?,?,?,NULL)",
                (action_id, session, kind, version, linked_case, encode(context)),
            )

    def finish(self, action_id, result):
        with self.open() as db:
            db.execute(
                "UPDATE actions SET result=? WHERE id=? AND result IS NULL",
                (encode(result), action_id),
            )

    def event(self, code, screening, build):
        with self.open() as db:
            session = self.session(db, code)
            row = db.execute(
                """SELECT version, data, result FROM actions JOIN versions
                ON versions.id=actions.version WHERE actions.session=? AND actions.id=?
                AND kind='screening'""",
                (session, screening),
            ).fetchone()
            if not row or not row["result"]:
                raise ValueError("Missing case")
            event, geometry = build(json.loads(row["data"]), json.loads(row["result"]))
            if geometry:
                db.execute(
                    "INSERT OR IGNORE INTO boundaries VALUES (?,?)",
                    (row["version"], encode(geometry)),
                )
            db.execute("INSERT INTO events VALUES (?,?)", (screening, encode(event)))

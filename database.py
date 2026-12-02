"""A profilok és játékalkalmak helyi tárolása."""

import math
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path


def running_process(settings):
    try:
        pid = int(settings["running_pid"])
        birth = float(settings["running_birth"])
    except (KeyError, ValueError, TypeError, OverflowError):
        return None
    if 0 < pid <= 2**31 - 1 and math.isfinite(birth) and birth > 0:
        return pid, birth
    return None


class Database:
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "launcher.sqlite3"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS profiles(
                    id TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE NOT NULL,
                    model TEXT NOT NULL DEFAULT 'default', skin BLOB);
                CREATE TABLE IF NOT EXISTS sessions(
                    id INTEGER PRIMARY KEY, profile TEXT NOT NULL
                    REFERENCES profiles(id) ON DELETE CASCADE,
                    version TEXT NOT NULL, started TEXT NOT NULL,
                    duration_ns INTEGER NOT NULL DEFAULT 0);
                CREATE INDEX IF NOT EXISTS by_profile ON sessions(profile, version);
                CREATE TABLE IF NOT EXISTS vx_catalog(
                    id TEXT PRIMARY KEY, original TEXT, title TEXT, description TEXT,
                    frame TEXT, hidden INTEGER, xp INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS vx_earned(
                    profile TEXT REFERENCES profiles(id) ON DELETE CASCADE,
                    id TEXT NOT NULL, xp INTEGER NOT NULL DEFAULT 0,
                    earned TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(profile,id));
                CREATE TABLE IF NOT EXISTS vx_equipped(
                    profile TEXT REFERENCES profiles(id) ON DELETE CASCADE,
                    slot TEXT, reward TEXT, PRIMARY KEY(profile,slot));
                CREATE TABLE IF NOT EXISTS vx_folders(
                    profile TEXT REFERENCES profiles(id) ON DELETE CASCADE,
                    path TEXT, PRIMARY KEY(profile,path));
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=3)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    def profiles(self):
        with self.connect() as db:
            return [
                dict(row) for row in db.execute("SELECT * FROM profiles ORDER BY name")
            ]

    def create(self, name, model="default"):
        name = name.strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", name):
            raise ValueError(
                "A név 3–16 angol betűt, számot vagy aláhúzást tartalmazhat."
            )
        if model not in ("slim", "default"):
            raise ValueError("Ismeretlen karmodell.")
        # Egyetlen profil-UUID mind a régi paritásos, mind a 18 elemű
        # vanilla skinválasztásban a kért geometriát adja.
        attempt = 0
        while True:
            candidate = uuid.uuid5(
                uuid.NAMESPACE_DNS, f"OfflinePlayer:{name}:{model}:{attempt}"
            )
            words = [
                int.from_bytes(candidate.bytes[i : i + 4], "big")
                for i in range(0, 16, 4)
            ]
            value = words[0] ^ words[1] ^ words[2] ^ words[3]
            signed = value if value < 2**31 else value - 2**32
            slim = model == "slim"
            if (signed % 2 == 1) == slim and (signed % 18 < 9) == slim:
                identity = str(candidate)
                break
            attempt += 1
        with self.connect() as db:
            try:
                db.execute(
                    "INSERT INTO profiles(id,name,model) VALUES(?,?,?)",
                    (identity, name, model),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("Ez a profilnév már foglalt.") from exc
        return identity

    def delete(self, identity):
        with self.connect() as db:
            db.execute("DELETE FROM profiles WHERE id=?", (identity,))

    def skin(self, identity, data, model):
        with self.connect() as db:
            db.execute(
                "UPDATE profiles SET skin=?, model=? WHERE id=?",
                (data, model, identity),
            )

    def settings(self):
        with self.connect() as db:
            return dict(db.execute("SELECT key,value FROM settings"))

    def save(self, **values):
        with self.connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO settings VALUES(?,?)",
                [(key, str(value)) for key, value in values.items()],
            )

    def start(self, identity, version, pid, birth):
        with self.connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO settings VALUES(?,?)",
                [("running_pid", str(pid)), ("running_birth", str(birth))],
            )
            return db.execute(
                "INSERT INTO sessions(profile,version,started) VALUES(?,?,?)",
                (identity, version, datetime.now(timezone.utc).isoformat()),
            ).lastrowid

    def finish(self, session, duration_ns):
        with self.connect() as db:
            db.execute(
                "DELETE FROM settings WHERE key IN ('running_pid','running_birth')"
            )
            db.execute(
                "UPDATE sessions SET duration_ns=? WHERE id=?", (duration_ns, session)
            )

    def stats(self, identity):
        with self.connect() as db:
            return db.execute(
                """SELECT version,SUM(duration_ns),MAX(started) FROM sessions
                                 WHERE profile=? GROUP BY version ORDER BY MAX(started) DESC""",
                (identity,),
            ).fetchall()

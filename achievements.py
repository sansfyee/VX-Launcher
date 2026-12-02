"""Helyi katalógus és profilonkénti, tartós VX-haladás."""
import hashlib
import json
import re
import time
from threading import Lock
from itertools import chain
from pathlib import Path
from zipfile import ZipFile, BadZipFile
from zlib import error as ZlibError

ID = re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+")
DEFINITION = re.compile(r"(?:data/minecraft/datapacks/[^/]+/)?(?:assets|data)/minecraft/advancements?/(.+)\.json")
XP = {"task": 25, "goal": 50, "challenge": 100}
REWARDS = {
    "diver": ("Profilcím", "Mélységjáró", 250),
    "stargazer": ("Profilcím", "Csillagtérképész", 1000),
    "forest": ("Téma", "Erdei alkony", 100),
    "nether": ("Téma", "A Nether kohója", 450),
    "end": ("Téma", "Az End pereme", 900),
    "amethyst": ("Keret", "Ametisztgeóda", 650),
    "sculk": ("Háttér", "Sculk-mélység", 800),
    "copper": ("Keret", "Rézkeret", 200),
    "sky": ("Háttér", "Sarki fény", 350),
    "spark": ("Animáció", "Csillagfény", 500),
}


def rank(xp):
    return next(name for limit, name in ((1500, "Legenda"), (750, "Mester"),
                (300, "Kalandor"), (100, "Felfedező"), (0, "Újonc")) if xp >= limit)


def fingerprint(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def language(raw, suffix):
    if suffix == ".json":
        return json.loads(raw)
    return dict(line.split("=", 1) for line in raw.decode("utf-8").splitlines()
                if "=" in line and not line.startswith("#"))


def component(value, translations):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(component(part, translations) for part in value)
    if not isinstance(value, dict):
        return ""
    return (value.get("text") or translations.get(value.get("translate"), "")
            or value.get("fallback", "")) + component(value.get("extra", []), translations)


def optional_stamp(path):
    try:
        return fingerprint(path)
    except FileNotFoundError:
        return None


def catalog(root, jar, metadata):
    # Az asset-index tartalmazza a telepített verzió magyar nyelvi fájlját.
    hungarian = {}
    index = str(metadata.get("assetIndex", {}).get("id", ""))
    dependencies = {}
    if re.fullmatch(r"[\w.-]+", index):
        index_path = root / "assets/indexes" / (index + ".json")
        dependencies[index_path] = optional_stamp(index_path)
        if dependencies[index_path]:
            objects = json.loads(index_path.read_bytes())["objects"]
            for key, spec in objects.items():
                if key.lower() in ("minecraft/lang/hu_hu.lang", "minecraft/lang/hu_hu.json"):
                    sha = spec.get("hash", "")
                    if re.fullmatch("[0-9a-f]{40}", sha):
                        asset = root / "assets/objects" / sha[:2] / sha
                        dependencies[asset] = optional_stamp(asset)
                        if dependencies[asset]:
                            hungarian = language(asset.read_bytes(), Path(key).suffix)
                    break
    with ZipFile(jar) as archive:
        english = {}
        for name in archive.namelist():
            lower = name.lower()
            if lower in ("assets/minecraft/lang/en_us.json", "assets/minecraft/lang/en_us.lang"):
                english = language(archive.read(name), Path(lower).suffix)
            if lower in ("assets/minecraft/lang/hu_hu.json", "assets/minecraft/lang/hu_hu.lang"):
                hungarian.update(language(archive.read(name), Path(lower).suffix))
        rows = []
        for name in archive.namelist():
            match = DEFINITION.fullmatch(name)
            if not match:
                continue
            path = match[1]
            display = json.loads(archive.read(name)).get("display") or {}
            frame = display.get("frame", "task")
            points = XP.get(frame, 0) if display and not path.startswith("recipes/") else 0
            title = display.get("title", "")
            rows.append(("minecraft:" + path, component(title, english),
                         component(title, hungarian), component(display.get("description"), hungarian),
                         frame, bool(display.get("hidden")), points))
        return rows, dependencies


class Scanner:
    def __init__(self, root, database):
        self.root, self.db = root, database
        self.seen = {}
        self.language_files = {}
        self.lock = Lock()

    def scan(self, profile, force=False, awards=None):
        with self.lock:
            return self._scan(profile, force, awards)

    def _scan(self, profile, force, awards):
        with self.db.connect() as db:
            extras = [Path(row[0]) for row in db.execute(
                "SELECT path FROM vx_folders WHERE profile=?", (profile,))]
        home = self.root / "profiles" / profile
        games = {home, self.root, *extras, *home.glob("vx-mods/*/forge/game")}
        cache, definitions, completed, events, errors = {}, [], set(), [], []
        for root in sorted(games):
            for jar in sorted((root / "versions").glob("*/*.jar")):
                meta = jar.with_suffix(".json")
                if jar.stem != jar.parent.name or not meta.is_file():
                    continue
                try:
                    stamp = (fingerprint(jar), fingerprint(meta))
                    dependencies = self.language_files.get(jar, {})
                    if self.seen.get(jar) == stamp and all(
                            optional_stamp(path) == old for path, old in dependencies.items()):
                        continue
                    data = json.loads(meta.read_bytes())
                    if not isinstance(data, dict):
                        raise ValueError("Érvénytelen verzióleíró.")
                    sha = data.get("downloads", {}).get("client", {}).get("sha1")
                    if not sha or "inheritsFrom" in data or data.get("id") != jar.stem:
                        continue
                    with jar.open("rb") as stream:
                        if hashlib.file_digest(stream, "sha1").hexdigest() != sha:
                            raise ValueError("A kliensfájl ellenőrzőösszege eltér.")
                    rows, dependencies = catalog(root, jar, data)
                    definitions.extend(rows)
                    self.language_files[jar] = dependencies
                    cache[jar] = stamp
                except (OSError, ValueError, KeyError, TypeError, AttributeError, BadZipFile, ZlibError) as exc:
                    errors.append(f"{jar.name}: {exc}")
        for game in games:
            saves = game / "saves"
            paths = chain(saves.glob(f"*/advancements/{profile}.json"),
                          saves.glob(f"*/players/advancements/{profile}.json"))
            for path in paths:
                try:
                    stamp = fingerprint(path)
                    if not force and self.seen.get(path) == stamp:
                        continue
                    for attempt in range(3):
                        try:
                            entries = json.loads(path.read_bytes())
                            if not isinstance(entries, dict):
                                raise ValueError("Hiányos világmentés")
                            break
                        except (OSError, ValueError):
                            if attempt == 2:
                                raise
                            time.sleep(.08)
                    completed.update(key for key, info in entries.items() if ID.fullmatch(key)
                                     and isinstance(info, dict) and info.get("done") is True)
                    cache[path] = stamp
                except (OSError, ValueError) as exc:
                    errors.append(f"{path.parent.parent.name}: {exc}")
        world_ids = completed.copy() if awards is not None else set()
        for path in (home / "vx-bridge").glob("*.vx"):
            try:
                completed.update(line for line in path.read_text("utf-8").splitlines()
                                 if ID.fullmatch(line))
                events.append(path)
            except (OSError, ValueError) as exc:
                errors.append(str(exc))
        with self.db.connect() as db:
            db.executemany("""INSERT INTO vx_catalog VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET original=excluded.original,
                title=COALESCE(NULLIF(excluded.title,''),vx_catalog.title),
                description=COALESCE(NULLIF(excluded.description,''),vx_catalog.description),
                frame=excluded.frame,hidden=excluded.hidden,xp=excluded.xp""", definitions)
            fresh = []
            for key in sorted(completed):
                if key.partition(":")[2].startswith("recipes/"):
                    continue
                inserted = db.execute("INSERT OR IGNORE INTO vx_earned(profile,id) VALUES(?,?)",
                                      (profile, key)).rowcount
                if inserted and key in world_ids:
                    reward = db.execute("SELECT title,xp FROM vx_catalog WHERE id=? AND xp>0",
                                        (key,)).fetchone()
                    if reward:
                        fresh.append((reward[0] or key, reward[1]))
            # A korábban ismeretlen, később telepített teljesítmény is kapjon XP-t.
            if definitions or completed:
                db.execute("""UPDATE vx_earned SET xp=(SELECT xp FROM vx_catalog WHERE id=vx_earned.id)
                    WHERE xp=0 AND id IN (SELECT id FROM vx_catalog WHERE xp>0)""")
        if awards is not None:
            awards.extend(fresh)
        self.seen.update(cache)
        for path in events:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                errors.append(f"{path.name}: {exc}")
        return errors


def snapshot(db, profile):
    with db.connect() as conn:
        rows = conn.execute("""SELECT c.id,c.title,c.description,c.frame,c.hidden,c.xp,
              e.earned,c.original FROM vx_catalog c LEFT JOIN vx_earned e
              ON c.id=e.id AND e.profile=? WHERE c.xp>0
              UNION ALL SELECT e.id,'','','custom',0,0,e.earned,'' FROM vx_earned e
              WHERE e.profile=? AND e.id NOT LIKE '%:recipes/%'
              AND NOT EXISTS(SELECT 1 FROM vx_catalog c WHERE c.id=e.id)
              ORDER BY 1""", (profile, profile)).fetchall()
        xp = conn.execute("SELECT COALESCE(SUM(xp),0) FROM vx_earned WHERE profile=?",
                          (profile,)).fetchone()[0]
        equipment = dict(conn.execute("SELECT slot,reward FROM vx_equipped WHERE profile=?", (profile,)))
    return rows, xp, equipment


def equip(database, profile, reward):
    slot, _, threshold = REWARDS[reward]
    with database.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        xp = db.execute("SELECT COALESCE(SUM(xp),0) FROM vx_earned WHERE profile=?", (profile,)).fetchone()[0]
        if xp < threshold:
            return
        current = db.execute("SELECT reward FROM vx_equipped WHERE profile=? AND slot=?", (profile, slot)).fetchone()
        if current and current[0] == reward:
            db.execute("DELETE FROM vx_equipped WHERE profile=? AND slot=?", (profile, slot))
        else:
            db.execute("INSERT OR REPLACE INTO vx_equipped VALUES(?,?,?)", (profile, slot, reward))

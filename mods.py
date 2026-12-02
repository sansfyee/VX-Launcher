"""Verziónként elkülönített Fabric- és Forge-modok és Modrinth-katalógus."""
import hashlib
import json
import os
import re
import shutil
import tomllib
import tempfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from version import VERSION
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


API = "https://api.modrinth.com/v2"
USER_AGENT = f"VX-Launcher/{VERSION} (https://github.com/sansfyee/VX-Launcher)"


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
    try:
        tmp.write_text(data, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def mod_metadata(jar, loader):
    def read_descriptor(name):
        if jar.getinfo(name).file_size > 2**20:
            raise ValueError("Túl nagy modleírás.")
        return jar.read(name).decode("utf-8-sig")

    if loader == "fabric":
        if "fabric.mod.json" not in jar.namelist():
            raise ValueError("A fájl nem Fabric-mod.")
        meta = json.loads(read_descriptor("fabric.mod.json"))
        if not isinstance(meta, dict) or "version" not in meta:
            raise ValueError("Hiányos Fabric-modleírás.")
        if meta.get("environment") == "server":
            raise ValueError("Ez a mod csak szerveren használható.")
        return [(meta.get("id"), meta.get("name"), meta["version"])]

    if "META-INF/mods.toml" in jar.namelist():
        entries = tomllib.loads(read_descriptor("META-INF/mods.toml")).get("mods")
        identity_key, name_key = "modId", "displayName"
    elif "mcmod.info" in jar.namelist():
        entries = json.loads(read_descriptor("mcmod.info"))
        if isinstance(entries, dict):
            entries = entries.get("modList")
        identity_key, name_key = "modid", "name"
    else:
        raise ValueError("Hiányzik a Forge-modleírás (mods.toml vagy mcmod.info).")
    if not isinstance(entries, list) or not entries or not all(isinstance(m, dict) for m in entries):
        raise ValueError("Hiányos Forge-modleírás.")
    result = []
    for mod in entries:
        version = mod.get("version") or "ismeretlen"
        if version == "${file.jarVersion}":
            version = "JAR-verzió"
            if "META-INF/MANIFEST.MF" in jar.namelist():
                match = re.search(r"^Implementation-Version: (.+)$", read_descriptor("META-INF/MANIFEST.MF"), re.M)
                if match:
                    version = match[1].strip()
        result.append((mod.get(identity_key), mod.get(name_key), version))
    return result


def overlaps(rows, candidate):
    ids = set(candidate.get("ids", [candidate["mod"]]))
    return any(ids.intersection(row.get("ids", [row["mod"]])) for row in rows.values())


class Store:
    def __init__(self, game, version, loader="fabric"):
        if loader not in ("fabric", "forge"):
            raise ValueError("Ismeretlen modbetöltő.")
        self.loader = loader
        self.version = version
        self.root = game / "vx-mods" / hashlib.sha256(version.encode()).hexdigest()
        if loader == "forge":
            self.root = self.root / "forge"
        self.index = self.root / "mods.json"

    def items(self):
        try:
            rows = json.loads(self.index.read_text("utf-8"))
            if not isinstance(rows, dict):
                raise ValueError
            for key, row in rows.items():
                if not isinstance(row, dict) or not all(
                    isinstance(row.get(field), str) for field in ("mod", "name", "version", "sha")
                ):
                    raise ValueError
                self.jar(row)
                if (not isinstance(row.get("enabled"), bool)
                        or not isinstance(row.get("requires"), list)
                        or any(not isinstance(dep, str) or dep not in rows or dep == key
                               for dep in row["requires"])):
                    raise ValueError
            return rows
        except FileNotFoundError:
            return {}
        except (ValueError, TypeError, UnicodeError) as exc:
            raise ValueError(f"Sérült modlista. Ellenőrizd vagy állítsd vissza ezt a fájlt: {self.index}") from exc

    def save(self, rows):
        atomic_write(self.index, json.dumps(rows, ensure_ascii=False))

    def jar(self, row):
        sha = row["sha"]
        if not re.fullmatch("[0-9a-f]{128}", sha):
            raise ValueError("Sérült helyi modlista.")
        return self.root / (sha + ".jar")

    def add(self, chunks, expected=None):
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as fp:
            tmp = Path(fp.name)
        try:
            digest = hashlib.sha512()
            with tmp.open("wb") as fp:
                for chunk in chunks:
                    fp.write(chunk)
                    digest.update(chunk)
            sha = digest.hexdigest()
            if expected is not None and sha != expected:
                raise ValueError("Eltérő SHA-512 ellenőrzőösszeg. A letöltés megszakadt.")
            with ZipFile(tmp) as jar:
                entries = mod_metadata(jar, self.loader)
                if jar.testzip() is not None:
                    raise ValueError("A JAR-fájl sérült. Telepítsd újra.")
            ids = [identity for identity, _, _ in entries]
            if any(not isinstance(i, str) or not re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}" if self.loader == "forge" else "[a-z][a-z0-9_-]{1,63}", i) for i in ids):
                raise ValueError("Érvénytelen modazonosító.")
            identity, name, version = entries[0]
            row = dict(mod=identity, name=str(name or identity), version=str(version),
                       sha=sha, enabled=True, requires=[], ids=ids)
            os.replace(tmp, self.jar(row))
            return row
        except (BadZipFile, zlib.error, EOFError) as exc:
            raise ValueError("A JAR-fájl sérült vagy nem ZIP-formátumú.") from exc
        finally:
            tmp.unlink(missing_ok=True)

    def clean(self):
        used = {self.jar(row) for row in self.items().values()}
        for path in self.root.glob("*.jar"):
            if path not in used:
                path.unlink(missing_ok=True)

    def local(self, path, *, upgrade_bridge=False):
        rows = self.items()
        try:
            with path.open("rb") as fp:
                row = self.add(iter(lambda: fp.read(262144), b""))
            bridge_key = "local-vx_achievement_bridge"
            if upgrade_bridge and row["mod"] == "vx_achievement_bridge" and bridge_key in rows:
                previous = rows.pop(bridge_key)
                row["enabled"] = previous["enabled"]
                row["requires"] = previous["requires"]
            if overlaps(rows, row):
                raise ValueError("Ez a mod már telepítve van.")
            rows["local-" + row["mod"]] = row
            self.save(rows)
        finally:
            self.clean()

    def change(self, key, remove=False):
        rows = self.items()
        row = rows[key]
        if remove or row["enabled"]:
            for other in rows.values():
                if key in other["requires"] and (other["enabled"] or remove):
                    raise ValueError(f"Előbb kezeld ezt a függő modot: {other['name']}")
        elif any(not rows[k]["enabled"] for k in row["requires"]):
            raise ValueError("Előbb kapcsold be a szükséges függőségeket.")
        if remove:
            del rows[key]
        else:
            row["enabled"] = not row["enabled"]
        self.save(rows)
        self.clean()

    def active_paths(self):
        paths = []
        rows = self.items()
        for row in rows.values():
            if row["enabled"]:
                if any(not rows[dep]["enabled"] for dep in row["requires"]):
                    raise ValueError(f"Kikapcsolt függőség: {row['name']}")
                path = self.jar(row)
                if not path.is_file():
                    raise ValueError(f"Hiányzó mod: {row['name']}. Telepítsd újra.")
                with path.open("rb") as fp:
                    if hashlib.file_digest(fp, "sha512").hexdigest() != row["sha"]:
                        raise ValueError(f"Sérült mod: {row['name']}. Telepítsd újra.")
                paths.append(path.resolve())
        return paths

    def launch_list(self):
        paths = self.active_paths()
        if paths:
            target = self.root / "active.txt"
            atomic_write(target, "\n".join(map(str, paths)))
            return target.resolve()
        (self.root / "active.txt").unlink(missing_ok=True)
        return None


    def prepare_forge_game(self):
        game = self.root / "game"
        mods = game / "mods"
        paths = self.active_paths()
        mods.mkdir(parents=True, exist_ok=True)
        desired = set()
        for source in paths:
            target = mods / ("vx-managed-" + source.name)
            desired.add(target)
            if target.is_file():
                with target.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha512").hexdigest() == source.stem:
                        continue
            with tempfile.NamedTemporaryFile(dir=mods, delete=False) as stream:
                tmp = Path(stream.name)
            try:
                shutil.copyfile(source, tmp)
                os.replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
        for old in mods.glob("vx-managed-*.jar"):
            if re.fullmatch(r"vx-managed-[0-9a-f]{128}\.jar", old.name) and old not in desired:
                old.unlink()
        return game


class Market:
    def __init__(self, session):
        self.session = session
        retry = Retry(total=2, backoff_factor=0.5, allowed_methods={"GET"},
                      status_forcelist=(502, 503, 504), respect_retry_after_header=False)
        session.mount("https://", HTTPAdapter(max_retries=retry))
        session.headers.update({"User-Agent": USER_AGENT})

    def get(self, route, **params):
        with self.session.get(API + route, params=params, timeout=(10, 25)) as response:
            response.raise_for_status()
            return response.json()

    def search(self, version, query, loader="fabric"):
        facets = [["project_type:mod"], ["categories:" + loader]]
        if version:
            facets.append(["versions:" + version])
        result = self.get("/search", query=query, limit=40, facets=json.dumps(facets),
                          index="relevance" if query else "downloads")
        if not isinstance(result, dict) or not isinstance(result.get("hits"), list):
            raise ValueError("Érvénytelen Modrinth-keresési válasz. Próbáld újra.")
        return [hit for hit in result["hits"] if isinstance(hit, dict)
                and hit.get("project_id") and hit.get("title") and hit.get("client_side") != "unsupported"]

    def install(self, store, project):
        rows = store.items()
        visiting = set()

        def resolve(key, pin=None):
            if key in visiting:
                raise ValueError("Körkörös modfüggőség.")
            if key in rows:
                row = rows[key]
                if pin and row.get("release") != pin:
                    raise ValueError(f"Eltérő függőségverzió: {row['name']}")
                visiting.add(key)
                for dep in row["requires"]:
                    resolve(dep)
                visiting.remove(key)
                row["enabled"] = True
                return
            visiting.add(key)
            if pin:
                release = self.get("/version/" + pin)
            else:
                versions = self.get("/project/" + key + "/version", loaders=json.dumps([store.loader]),
                                    game_versions=json.dumps([store.version]))
                if not versions:
                    raise ValueError("Nincs kompatibilis kiadás: " + key)
                release = next((v for v in versions if v["version_type"] == "release"), versions[0])
            if (release["project_id"] != key or store.version not in release["game_versions"]
                    or store.loader not in release["loaders"]):
                raise ValueError("A függőség nem kompatibilis: " + key)
            required = []
            for dep in release["dependencies"]:
                if dep["dependency_type"] == "required":
                    child = dep.get("project_id")
                    if not child and dep.get("version_id"):
                        child = self.get("/version/" + dep["version_id"])["project_id"]
                    if not child:
                        raise ValueError("Kézzel telepítendő függőség: " + str(dep.get("file_name")))
                    resolve(child, dep.get("version_id"))
                    required.append(child)
            files = [f for f in release["files"] if f["filename"].lower().endswith(".jar")]
            if not files:
                raise ValueError("A kiadás nem tartalmaz JAR-fájlt.")
            artifact = next((f for f in files if f["primary"]), files[0])
            sha = artifact.get("hashes", {}).get("sha512")
            if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{128}", sha):
                raise ValueError("Hiányzó vagy hibás SHA-512 a Modrinth fájlleírásában.")
            url = urlsplit(artifact["url"])
            if url.scheme != "https" or url.hostname != "cdn.modrinth.com":
                raise ValueError("Ismeretlen letöltési hely.")
            with self.session.get(artifact["url"], stream=True, timeout=(10, 40)) as response:
                response.raise_for_status()
                row = store.add(response.iter_content(262144), sha)
            if overlaps(rows, row):
                raise ValueError("Már telepítve van azonos azonosítójú mod.")
            row.update(release=release["id"], requires=required)
            rows[key] = row
            visiting.remove(key)
        try:
            resolve(project)
            store.save(rows)
        finally:
            store.clean()

"""Vanilla verziók telepítése, integritásvizsgálata és folyamatfelügyelet."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from queue import Empty, Queue
from pathlib import Path
from unittest.mock import patch

import psutil
import requests
from minecraft_launcher_lib import command, natives, runtime, utils
from minecraft_launcher_lib._helper import download_file, parse_rule_list
from PyQt6.QtCore import QThread, pyqtSignal

from skin_manager import activate

MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
CREATE_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def safe(base, relative):
    result = (base / relative).resolve()
    if not result.is_relative_to(base.resolve()):
        raise ValueError("Érvénytelen útvonal a verzióleírásban.")
    return result


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha1").hexdigest()


class Session(requests.Session):
    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (6, 25))
        response = super().request(method, url, **kwargs)
        response.raise_for_status()
        return response


class Worker(QThread):
    status = pyqtSignal(str)
    error = pyqtSignal(str)

    def run(self):
        try:
            self.execute()
        except Exception as exc:
            self.error.emit(f"A művelet megszakadt. {exc}")


class Catalog(Worker):
    result = pyqtSignal(object, bool)

    def __init__(self, root):
        super().__init__()
        self.root = root

    def execute(self):
        local = {}
        for path in (self.root / "versions").glob("*/*.json"):
            if path.parent.name != path.stem:
                continue
            try:
                data = read(path)
                if data["id"] == path.stem and path.with_suffix(".jar").is_file():
                    local[path.stem] = {
                        "id": path.stem,
                        "type": data["type"],
                        "local": True,
                    }
            except (OSError, ValueError, KeyError, TypeError):
                continue
        self.result.emit(local, False)
        try:
            with Session() as session:
                response = session.get(MANIFEST)
                raw = {v["id"]: v for v in response.json()["versions"]}
                # A 8.0-s API elrejti a hash-t és a timeoutot. Ugyanazt a választ
                # használjuk a könyvtár listájához és a hitelesített telepítéshez.
                with patch.object(
                    utils, "get_requests_response_cache", return_value=response
                ):
                    rows = utils.get_version_list()
            remote = {v["id"]: dict(raw[v["id"]], local=v["id"] in local) for v in rows}
            remote.update({k: v for k, v in local.items() if k not in remote})
            self.result.emit(remote, True)
            self.status.emit("A verziólista naprakész.")
        except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
            self.status.emit(f"Offline mód • {len(local)} helyi verzió. {exc}")


def required_java(meta):
    if "javaVersion" in meta:
        return int(meta["javaVersion"]["majorVersion"])
    match = re.match(r"1\.(\d+)(?:\.(\d+))?", meta["id"])
    if match:
        minor, point = int(match[1]), int(match[2] or 0)
        if (minor, point) >= (20, 5):
            return 21
        if minor >= 18:
            return 17
        if minor == 17:
            return 16
    return 8


def java_environment():
    env = os.environ.copy()
    if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if original is None:
            env.pop("LD_LIBRARY_PATH", None)
        else:
            env["LD_LIBRARY_PATH"] = original
    return env


def java_binary(meta, root, custom):
    exe = "java.exe" if os.name == "nt" else "java"
    component = meta.get("javaVersion", {}).get("component", "jre-legacy")
    home = os.getenv("JAVA_HOME")
    candidates = (
        [custom]
        if custom
        else [
            runtime.get_executable_path(component, root),
            str(Path(home) / "bin" / exe) if home else None,
            shutil.which(exe),
        ]
    )
    need = required_java(meta)
    details = []
    compatible = []
    for path in dict.fromkeys(filter(None, candidates)):
        try:
            result = subprocess.run(
                [path, "-version"],
                check=False,
                stderr=subprocess.STDOUT,
                stdout=subprocess.PIPE,
                text=True,
                errors="replace",
                timeout=10,
                creationflags=CREATE_FLAGS,
                env=java_environment(),
            )
            match = re.search(r'\bversion\s+"(?:1\.)?(\d+)', result.stdout)
            if result.returncode == 0 and match:
                if int(match[1]) == need:
                    return path
                if int(match[1]) > need:
                    compatible.append((int(match[1]), path))
                details.append(f"{path} → Java {match[1]}")
            else:
                details.append(f"{path} → ismeretlen verzió")
        except (OSError, subprocess.TimeoutExpired) as exc:
            details.append(str(exc))
    if compatible:
        return min(compatible)[1]
    raise ValueError(
        f"A(z) {meta['id']} verzióhoz legalább Java {need} kell. "
        "Állíts be megfelelő Java futtatót. " + " / ".join(details)
    )


def ram_limit():
    total = psutil.virtual_memory().total // 2**20
    return max(256, (total - min(2048, total // 4)) // 256 * 256)


class DownloadThread(QThread):
    def __init__(self, queue, stop, fetch, completed):
        super().__init__()
        self.queue, self.stop = queue, stop
        self.fetch, self.completed = fetch, completed
        self.failure = None

    def run(self):
        while not self.stop.is_set():
            try:
                path, spec = self.queue.get_nowait()
            except Empty:
                return
            try:
                self.fetch(path, spec)
                self.completed()
            except Exception as exc:
                self.failure = exc
                self.stop.set()
                return


class Installer:
    def __init__(self, root, game, online, progress, status):
        self.root, self.game, self.online = root, game, online
        self.progress, self.status = progress, status
        self.threads = threading.local()
        self.sessions = []

    def close(self):
        for session in self.sessions:
            session.close()

    def fetch(self, path, spec):
        path = safe(self.root, path)
        expected = spec["sha1"]
        if not re.fullmatch(r"[0-9a-f]{40}", expected):
            raise ValueError("Érvénytelen SHA1 a verzióleírásban.")
        if path.is_file() and digest(path) == expected:
            return path
        if not self.online:
            raise ValueError(
                f"Hiányzó vagy sérült fájl: {path.name}. Online javítás szükséges."
            )
        if not hasattr(self.threads, "session"):
            self.threads.session = Session()
            self.sessions.append(self.threads.session)
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(2):
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                temp = Path(tmp.name)
            try:
                received = download_file(
                    spec["url"],
                    str(temp),
                    sha1=expected,
                    session=self.threads.session,
                    minecraft_directory=self.root,
                    overwrite=True,
                )
                if not received:
                    raise ValueError(f"A szerver nem adott teljes fájlt: {path.name}")
                os.replace(temp, path)
                return path
            except Exception:
                if attempt:
                    raise
            finally:
                temp.unlink(missing_ok=True)

    def prepare(self, entry, settings, launch):
        version = entry["id"]
        if not re.fullmatch(r"[A-Za-z0-9_. +\-]+", version) or version in (".", ".."):
            raise ValueError("Érvénytelen verzióazonosító.")
        directory = safe(self.root, Path("versions") / version)
        path = directory / (version + ".json")
        receipt = directory / "metadata.sha1"
        if entry.get("sha1"):
            self.fetch(path, entry)
            receipt.write_text(entry["sha1"], "ascii")
        elif receipt.exists() and digest(path) != receipt.read_text("ascii"):
            raise ValueError(
                "Sérült verzióleírás. Frissítsd online a listát a javításhoz."
            )
        meta = read(path)
        if meta["id"] != version or "inheritsFrom" in meta:
            raise ValueError("Ez a launcher önálló vanilla verziókat kezel.")
        java = java_binary(meta, self.root, settings["java"]) if launch else None
        jar = directory / (version + ".jar")
        jobs = {jar: meta["downloads"]["client"]}
        for lib in meta["libraries"]:
            if not parse_rule_list(lib.get("rules", []), {}):
                continue
            downloads = lib["downloads"]
            artifacts = [downloads["artifact"]] if "artifact" in downloads else []
            native = natives.get_natives(lib)
            if native:
                artifacts.append(downloads["classifiers"][native])
            for spec in artifacts:
                jobs[safe(self.root / "libraries", spec["path"])] = spec
        if meta.get("logging", {}).get("client"):
            spec = meta["logging"]["client"]["file"]
            jobs[safe(self.root / "assets/log_configs", spec["id"])] = spec
        copies = []
        if "assetIndex" in meta:
            spec = meta["assetIndex"]
            index = read(
                self.fetch(
                    safe(self.root / "assets/indexes", spec["id"] + ".json"), spec
                )
            )
            for name, item in index["objects"].items():
                sha = item["hash"]
                suffix = sha[:2] + "/" + sha
                obj = safe(self.root / "assets/objects", suffix)
                jobs[obj] = {
                    "url": "https://resources.download.minecraft.net/" + suffix,
                    "sha1": sha,
                }
                for enabled, dest in (
                    (index.get("virtual"), self.root / "assets/virtual" / spec["id"]),
                    (index.get("map_to_resources"), self.game / "resources"),
                ):
                    if enabled:
                        copies.append((obj, safe(dest, name), sha))
        self.status.emit("Játékfájlok SHA1-ellenőrzése és telepítése…")
        total = len(jobs)
        self.progress.emit(0, total)
        queue = Queue()
        for item in jobs.items():
            queue.put(item)
        stop, guard = threading.Event(), threading.Lock()
        count = 0

        def completed():
            nonlocal count
            with guard:
                count += 1
                if count == total or count % max(1, total // 200) == 0:
                    self.progress.emit(count, total)

        threads = [
            DownloadThread(queue, stop, self.fetch, completed)
            for _ in range(min(8, total))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.wait()
        for thread in threads:
            if thread.failure is not None:
                raise thread.failure
        for obj, dest, sha in copies:
            if not dest.exists() or digest(dest) != sha:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(obj, dest)
        natives.extract_natives(version, self.root, directory / "natives")
        return java, jar


class Game(Worker):
    progress = pyqtSignal(int, int)
    log = pyqtSignal(str)
    playing = pyqtSignal()
    ended = pyqtSignal(int)
    installed = pyqtSignal(str)

    def __init__(self, root, db, entry, profile, settings, online, launch):
        super().__init__()
        self.root, self.db, self.entry = root, db, entry
        self.profile, self.settings = profile, settings
        self.online, self.launch = online, launch

    def execute(self):
        active = self.db.settings()
        if "running_pid" in active:
            try:
                previous = psutil.Process(int(active["running_pid"]))
                if (
                    previous.create_time() == float(active["running_birth"])
                    and previous.status() != psutil.STATUS_ZOMBIE
                ):
                    raise ValueError(
                        "Az előző Minecraft-folyamat még fut. Előbb lépj ki a játékból."
                    )
            except psutil.NoSuchProcess:
                pass
        version = self.entry["id"]
        profile, opts = self.profile, self.settings
        game = self.root / "profiles" / profile["id"]
        game.mkdir(parents=True, exist_ok=True)
        installer = Installer(self.root, game, self.online, self.progress, self.status)
        try:
            java, jar = installer.prepare(self.entry, opts, self.launch)
        finally:
            installer.close()
        self.installed.emit(version)
        if not self.launch:
            self.status.emit("A telepítés és ellenőrzés befejeződött.")
            return
        note = activate(game, jar, profile)
        if note:
            self.log.emit(note)
        ram = min(int(opts["ram"]), ram_limit())
        options = dict(
            enableLoggingConfig=True,
            username=profile["name"],
            uuid=profile["id"],
            token="0",
            gameDirectory=str(game),
            executablePath=java,
            customResolution=True,
            resolutionWidth=str(opts["width"]),
            resolutionHeight=str(opts["height"]),
            jvmArguments=[f"-Xms{min(512, ram)}M", f"-Xmx{ram}M"],
        )
        args = command.get_minecraft_command(version, str(self.root), options)
        # A 8.0-s könyvtár ezt a két opcionális fiókmezőt literálisan hagyja.
        args = ["" if arg in ("${clientid}", "${auth_xuid}") else arg for arg in args]
        log = game / "launcher-latest.log"
        self.status.emit("Minecraft indítása…")
        reports = game / "crash-reports"
        known = {p: p.stat().st_mtime_ns for p in reports.glob("crash-*.txt")}
        with log.open("wb") as output, log.open("rb") as reader:
            proc = subprocess.Popen(
                args,
                cwd=game,
                stdout=output,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=CREATE_FLAGS,
                env=java_environment(),
            )
            start = time.monotonic_ns()
            session = None
            try:
                try:
                    birth = psutil.Process(proc.pid).create_time()
                except psutil.NoSuchProcess:
                    birth = 0.0
                session = self.db.start(profile["id"], version, proc.pid, birth)
                self.playing.emit()
                while proc.poll() is None:
                    try:
                        proc.wait(timeout=0.15)
                    except subprocess.TimeoutExpired:
                        chunk = reader.read(65536)
                        if chunk:
                            self.log.emit(chunk.decode("utf-8", "replace"))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                elapsed = time.monotonic_ns() - start
                if session is not None:
                    self.db.finish(session, elapsed)
            while chunk := reader.read(65536):
                self.log.emit(chunk.decode("utf-8", "replace"))
        self.log.emit(f"\nA teljes folyamatnapló: {log}")
        if proc.returncode:
            try:
                changed = [
                    p
                    for p in reports.glob("crash-*.txt")
                    if p.stat().st_mtime_ns != known.get(p)
                ]
                if changed:
                    report = max(changed, key=lambda p: p.stat().st_mtime_ns)
                    with report.open("rb") as stream:
                        self.log.emit(
                            f"\nÖsszeomlási jelentés: {report}\n"
                            + stream.read(128 * 1024).decode("utf-8", "replace")
                        )
            except OSError as exc:
                self.log.emit(f"\nA jelentés olvasása sikertelen: {exc}")
        self.ended.emit(proc.returncode)

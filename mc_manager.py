"""Vanilla verziók telepítése, integritásvizsgálata és folyamatfelügyelet."""

import codecs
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

import psutil
import requests
from minecraft_launcher_lib import command, natives, runtime
from minecraft_launcher_lib._helper import parse_rule_list, get_library_path
from PyQt6.QtCore import QThread, pyqtSignal

from minecraft_launcher_lib.mod_loader import get_mod_loader
from database import running_process
from mods import Store, atomic_write
from achievements import Scanner, snapshot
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
                if "inheritsFrom" not in data and data["id"] == path.stem and path.with_suffix(".jar").is_file():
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
                rows = response.json()["versions"]
            remote = {v["id"]: dict(v, local=v["id"] in local) for v in rows}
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
        if os.name == "nt" and Path(path).name.lower() == "javaw.exe":
            console_java = Path(path).with_name("java.exe")
            if console_java.is_file():
                path = str(console_java)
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
                checksum = hashlib.sha1()
                with self.threads.session.get(spec["url"], stream=True) as response:
                    with temp.open("wb") as stream:
                        for chunk in response.iter_content(262144):
                            stream.write(chunk)
                            checksum.update(chunk)
                if checksum.hexdigest() != expected:
                    raise ValueError(f"Eltérő SHA1 ellenőrzőösszeg: {path.name}")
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


def loader_ready(root, target, version):
    """Ellenőrzi a tárolt betöltőprofilt és a hiányzó könyvtárakat."""
    if not isinstance(target, str) or not re.fullmatch(r"[A-Za-z0-9_.+ -]+", target) or target in (".", ".."):
        return False
    try:
        meta = read(safe(root, Path("versions") / target / (target + ".json")))
        if not isinstance(meta, dict) or meta.get("id") != target or meta.get("inheritsFrom") != version:
            return False
        for lib in meta.get("libraries", []):
            if parse_rule_list(lib.get("rules", []), {}) and not safe(root, Path(get_library_path(lib["name"], root)).resolve()).is_file():
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


class Game(Worker):
    progress = pyqtSignal(int, int)
    log = pyqtSignal(str)
    playing = pyqtSignal()
    ended = pyqtSignal(int)
    installed = pyqtSignal(str)

    def __init__(self, root, db, entry, profile, settings, online, launch, scanner=None):
        super().__init__()
        self.scanner = scanner or Scanner(root, db)
        self.root, self.db, self.entry = root, db, entry
        self.profile, self.settings = profile, settings
        self.online, self.launch = online, launch

    def execute(self):
        active = self.db.settings()
        marker = running_process(active)
        if marker is not None:
            pid, birth = marker
            try:
                previous = psutil.Process(pid)
                if (
                    previous.create_time() == birth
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
        loader = opts.get("loader", "fabric")
        store = Store(game, version, loader)
        active_mods = store.launch_list() if self.launch and loader == "fabric" else None
        if loader == "forge":
            game = store.prepare_forge_game() if self.launch else store.root / "game"
        use_loader = loader == "forge" or bool(active_mods) or (
            not self.launch and any(row["enabled"] for row in store.items().values())
        )
        installer = Installer(self.root, game, self.online, self.progress, self.status)
        try:
            java, jar = installer.prepare(self.entry, opts, self.launch or use_loader)
        finally:
            installer.close()
        target = version
        if use_loader:
            key = loader + "-install:" + version
            target = active.get(key)
            if not self.launch or not loader_ready(self.root, target, version):
                if not self.online:
                    raise ValueError(f"A {loader.title()} telepítéséhez vagy javításához internetkapcsolat szükséges.")
                self.status.emit(f"{loader.title()} betöltő telepítése…")
                target = get_mod_loader(loader).install(version, self.root, java=java,
                    callback={"setStatus": self.status.emit})
                self.db.save(**{key: target})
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
        # Indítás előtt importáljuk a régi világokat, így a játék közbeni üzenetek
        # csak az ezután megszerzett teljesítményeket jelzik.
        try:
            self.scanner.scan(profile["id"])
        except (OSError, ValueError) as exc:
            self.log.emit(f"VX-szinkronizálás: {exc}")
        self.native_toasts = False
        if active_mods:
            if version == "1.20.1":
                outbox = game / "vx-bridge"
                options["jvmArguments"].append("-Dvx.achievement.outbox=" + str(outbox))
                bridge = store.items().get("local-vx_achievement_bridge", {})
                if bridge.get("enabled") and bridge.get("version") == "1.1.0":
                    rows, _, _ = snapshot(self.db, profile["id"])
                    available = {r[0]: [r[1] or r[0], r[5]] for r in rows if r[5] and not r[6]}
                    try:
                        atomic_write(outbox / "jutalmak.json", json.dumps(available, ensure_ascii=False))
                        self.native_toasts = True
                    except OSError as exc:
                        self.log.emit(f"VX-értesítések: {exc}")
                    if self.native_toasts:
                        options["jvmArguments"].append("-Dvx.achievement.toasts=true")
            options["jvmArguments"].append("-Dfabric.addMods=@" + str(active_mods))
        args = command.get_minecraft_command(target, str(self.root), options)
        # A 8.0-s könyvtár ezt a két opcionális fiókmezőt literálisan hagyja.
        args = ["" if arg in ("${clientid}", "${auth_xuid}") else arg for arg in args]
        log = game / "launcher-latest.log"
        self.status.emit("Minecraft indítása…")
        reports = game / "crash-reports"
        known = {p: p.stat().st_mtime_ns for p in reports.glob("crash-*.txt")}
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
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
                            self.log.emit(decoder.decode(chunk))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                elapsed = time.monotonic_ns() - start
                if session is not None:
                    self.db.finish(session, elapsed)
            while chunk := reader.read(65536):
                self.log.emit(decoder.decode(chunk))
            tail = decoder.decode(b"", final=True)
            if tail:
                self.log.emit(tail)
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

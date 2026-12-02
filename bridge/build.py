"""Fordítás: python bridge/build.py <fordítási osztályútvonal> (JDK 17+)."""
import subprocess
import sys
import tempfile
from pathlib import Path
import os
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as work:
    subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-source", "17", "-target", "17",
                    "-proc:none", "-cp", os.pathsep.join(sys.argv[1:]), "-d", work,
                    *map(str, sorted((root / "src").rglob("*.java")))], check=True)
    with ZipFile(root / "vx-achievement-bridge-1.20.1.jar", "w", ZIP_DEFLATED) as jar:
        for folder in (Path(work), root / "resources"):
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    jar.write(path, path.relative_to(folder))

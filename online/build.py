"""Makes the page that runs the whole demo in a browser: python3 online/build.py FOLDER. Any host of plain files can serve it.

Look at it here: python3 -m http.server -d FOLDER 4320"""

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent / "server"
# Python for browsers. The page has its own copy of everything, so that it depends on nobody else's site.
CORE_FROM = "https://registry.npmjs.org/pyodide/-/pyodide-314.0.8.tgz"
CORE = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip")
LOCK_SHA256 = "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010"  # names each part's fingerprint
CORE_SHA256 = "9a52704e0ae5b07aaacb8e4fed9f1658e8024694a078695ea45ac79dee4cefcb"
NOT_ON_PYPI = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
PACKAGES = ("lxml", "pynacl", "cffi")
# With the versions of server/requirements.txt where it names one.
FROM_PYPI = ("flask", "stellar-sdk", "segno", "requests", "pydantic==2.14.4", "pydantic-core==2.50.5")
NEEDED = """annotated-types blinker certifi charset-normalizer click idna itsdangerous jinja2 mnemonic pycparser
requests-sse typing-extensions typing-inspection urllib3 werkzeug xdrlib3""".split()
FOR = [f"--platform={one}" for one in ("pyemscripten_2026_0_wasm32", "any")]


def fetched(url):
    """Some hosts refuse the name that Python gives itself."""
    with urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "bankfile-build"}), timeout=300
    ) as answer:
        return answer.read()


def right(name, content, digest):
    if hashlib.sha256(content).hexdigest() != digest:
        sys.exit(f"{name} is not the file that it should be.")
    return content


def python_for_browsers(folder):
    folder.mkdir(exist_ok=True)
    core = tarfile.open(fileobj=io.BytesIO(right("Pyodide", fetched(CORE_FROM), CORE_SHA256)))
    for name in (*CORE, "pyodide-lock.json"):
        (folder / name).write_bytes(core.extractfile(f"package/{name}").read())
    lock = right("The lock", (folder / "pyodide-lock.json").read_bytes(), LOCK_SHA256)
    for name in PACKAGES:
        part = json.loads(lock)["packages"][name]
        path = folder / part["file_name"]
        if not path.exists():
            path.write_bytes(fetched(NOT_ON_PYPI + path.name))
        right(path.name, path.read_bytes(), part["sha256"])


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copytree(HERE.parent / "pages", folder, dirs_exist_ok=True)
    for name in ("page.js", "worker.js", "in_browser.py"):
        shutil.copy(HERE / name, folder)
    index = folder / "index.html"
    index.write_text(
        index.read_text().replace(
            '<script src="./check.js">', '<script src="./page.js"></script>\n<script src="./check.js">'
        )
    )
    python_for_browsers(folder / "python")
    fixed = {
        one.split("==")[0].lower(): one
        for one in re.findall(r"^([\w-]+==[\w.]+)", (SERVER / "requirements.txt").read_text(), re.M)
    }
    get = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "-q",
        "--only-binary=:all:",
        "--python-version=314",
        "-d",
        folder,
        *FOR,
    ]
    subprocess.run([*get, "--no-deps", *(fixed.get(name, name) for name in FROM_PYPI), *NEEDED], check=True)
    # Its compiled part does not run in a browser, and it goes on without.
    subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", "-d", folder, "markupsafe"], check=True)
    # `serve` is only imported by the start command, and never called here.
    with zipfile.ZipFile(folder / "bankfile.zip", "w", zipfile.ZIP_DEFLATED) as parts:
        for path in sorted([*(SERVER / "bankfile").rglob("*"), *(SERVER / "bankfiles").rglob("*")]):
            if path.is_file() and "__pycache__" not in path.parts:
                parts.write(path, path.relative_to(SERVER))
        parts.writestr("waitress.py", "serve = None\n")
        parts.write(HERE.parent / "contract/wasm/bankfile.wasm", "contract/bankfile.wasm")
    wheels = sorted(path.name for path in folder.glob("*.whl"))
    compiled = sorted(f"python/{path.name}" for path in (folder / "python").glob("*.whl"))
    (folder / "parts.json").write_text(json.dumps({"compiled": compiled, "wheels": wheels}))
    print(f"{sum(path.stat().st_size for path in folder.rglob('*') if path.is_file()) // 1024} KB in {folder}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

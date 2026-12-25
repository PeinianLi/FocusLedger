"""Verify an isolated source checkout and the wheel a user would install."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
CHECKS = ("static", "unit", "browser", "wheel")


def run(*args: str, cwd: Path = ROOT) -> None:
    subprocess.run(args, cwd=cwd, check=True)


def static() -> None:
    run("git", "-c", "core.safecrlf=false", "diff", "--check", "HEAD")
    run("ruff", "check", "--no-cache", "--select", "E9,F", "focusledger", "tests", "scripts")
    for js in sorted((ROOT / "focusledger/server/static").glob("*.js")):
        run("node", "--check", str(js))


def tests(pattern: str) -> None:
    run(PYTHON, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", pattern)


def wheel(temp: Path) -> None:
    source = temp / "source"
    source.mkdir()
    for name in ("pyproject.toml", "README.md"):
        shutil.copyfile(ROOT / name, source / name)
    # Build from package inputs only. Keep build output and local ledgers out of the checkout.
    pkg = ROOT / "focusledger"
    for file in pkg.rglob("*"):
        if file.is_file() and file.suffix in {".py", ".sql", ".css", ".js", ".html", ".svg"}:
            dest = source / file.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)
    run(PYTHON, "-m", "pip", "wheel", "--no-index", "--no-deps", "--no-build-isolation",
        "--wheel-dir", str(temp), ".", cwd=source)
    (artifact,) = temp.glob("focusledger-*.whl")
    with ZipFile(artifact) as archive:
        shipped = set(archive.namelist())
        expected = {f.relative_to(source).as_posix() for f in (source / "focusledger").rglob("*") if f.is_file()}
        missing = expected - shipped
        if missing:
            raise RuntimeError(f"Missing package files: {sorted(missing)}")
        if any(path.endswith((".db", ".sqlite", ".sqlite3", ".env", ".eml")) for path in shipped):
            raise RuntimeError("Unexpected local data in wheel")
    target = temp / "installed"
    run(PYTHON, "-m", "pip", "install", "--no-index", "--no-compile", "--no-deps",
        "--target", str(target), str(artifact), cwd=temp)
    run(PYTHON, "-I", "-B", "-c", """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import focusledger
from focusledger.services import analyst, bench, report
from focusledger.server.app import create_server
from focusledger.cli import main
assert Path(focusledger.__file__).is_relative_to(Path(sys.argv[1]))
assert analyst.TOOLS and bench.build_cases and create_server
assert "FocusLedger" in report.render_report_html({})
main(["init"])
main(["status"])
""", str(target), cwd=temp)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", choices=CHECKS, default=CHECKS)
    parser.add_argument("--browser-channel", choices=("msedge", "chrome"))
    args = parser.parse_args()
    os.environ.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    if args.browser_channel:
        os.environ["FOCUSLEDGER_BROWSER_CHANNEL"] = args.browser_channel
    for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
        os.environ.pop(key, None)
    for check in args.only:
        with tempfile.TemporaryDirectory(prefix="focusledger-verify-") as folder:
            temp = Path(folder)
            os.environ["FOCUSLEDGER_DATA_DIR"] = str(temp / "ledger")
            print(f"Running {check}", flush=True)
            if check == "static":
                static()
            elif check == "wheel":
                wheel(temp)
            else:
                tests("test*.py" if check == "unit" else "browser_smoke.py")
        print(f"Passed {check}", flush=True)


if __name__ == "__main__":
    main()

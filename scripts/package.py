#!/usr/bin/env python3
"""Build the public laptop download from a small allowlist of source files."""
import argparse
import hashlib
from pathlib import Path
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
NAME = "Dashboard"
RUNTIME = (
    "LICENSE", "README.md", "VERSION", "Open Dashboard.command", "Open Dashboard.cmd", "Open Dashboard.sh",
    "bridge.py", "tv_input.py", "appearance.py", "home_editor.py", "launcher_target.py", "paths.py",
    "web/index.html", "web/dashboard.css", "web/dashboard.js", "web/remote.html", "web/control.css", "web/control.js",
    "web/appearance.html", "web/appearance.css", "web/appearance.js",
    "fast_input/RemoteInput.java", "fast_input/remote-input.jar", "fast_input/build.sh",
    "scripts/install-platform-tools.sh", "scripts/package.py",
    "tests/browser_smoke.py", "tests/browser_cases.js",
)
EXECUTABLES = {
    "Open Dashboard.command", "Open Dashboard.sh", "fast_input/build.sh",
    "scripts/install-platform-tools.sh", "scripts/package.py",
    "tests/browser_smoke.py", "tests/browser_cases.js",
}


def package(output):
    files = set(RUNTIME)
    for pattern in ("docs/*.md", "docs/dashboard.png", "tests/test_*.py"):
        files.update(path.relative_to(ROOT).as_posix() for path in ROOT.glob(pattern))
    for name in files:
        path = ROOT / name
        if path.is_symlink() or not path.is_file() or ROOT not in path.resolve().parents:
            raise SystemExit(f"Missing or invalid release file: {name}")
    output.mkdir(parents=True, exist_ok=True)
    archive = output / (NAME + ".zip")
    with tempfile.TemporaryDirectory(dir=output) as temp:
        candidate = Path(temp) / archive.name
        with zipfile.ZipFile(candidate, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for name in sorted(files):
                member = zipfile.ZipInfo(NAME + "/" + name, date_time=(2020, 1, 1, 0, 0, 0))
                member.create_system = 3
                mode = 0o755 if name in EXECUTABLES else 0o644
                member.external_attr = (0o100000 | mode) << 16
                bundle.writestr(member, (ROOT / name).read_bytes(),
                                compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
        sums = Path(temp) / "SHA256SUMS.txt"
        sums.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
        candidate.replace(archive)
        sums.replace(output / sums.name)
    print(archive)
    print(f"SHA-256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    package(parser.parse_args().output.resolve())

"""Fetch the pinned, relocatable Postgres 16 binaries the desktop app bundles.

Downloads the archive named in desktop/postgres.lock.json, verifies its sha256
before unpacking anything, and unpacks it to <dest>/{bin,lib,share}. It then
checks with `otool -L` that no Mach-O file links an absolute path outside
/usr/lib and /System, so the tree still works once copied into the .app.

The source is zonky's embedded-postgres-binaries jar (a jar wrapping a .txz of
EDB's macOS build), whose binaries use @rpath/@loader_path already: nothing is
rewritten, so the original code signatures stay valid. The only absolute links
are the optional PL/Perl, PL/Python and PL/Tcl modules, which load EDB's
"language pack" from /Library/edb; Ledger uses none of them, so they (and their
extension control/SQL files) are deleted before the check.

Usage: python scripts/fetch_postgres.py [--dest postgres]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCK_FILE = REPO_ROOT / "desktop" / "postgres.lock.json"

MACHO_MAGICS = {
    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",  # 32-bit
    b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",  # 64-bit
    b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",  # universal (fat)
}
ALLOWED_ABSOLUTE = ("/usr/lib/", "/System/")
# Procedural-language modules that link /Library/edb/languagepack/...; unused by Ledger.
PRUNED_MARKERS = ("plperl", "plpython", "pltcl")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_macho(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as f:
        return f.read(4) in MACHO_MAGICS


def bad_links(path: Path) -> list[str]:
    """Absolute dylib references outside the system locations."""
    out = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True, check=True)
    bad: list[str] = []
    for line in out.stdout.splitlines():
        if not line.startswith("\t"):
            continue  # the file name / "(architecture x)" headers
        ref = line.strip().split(" (compatibility", 1)[0]
        if ref.startswith("/") and not ref.startswith(ALLOWED_ABSOLUTE) and ref not in bad:
            bad.append(ref)  # deduplicated across the slices of a universal binary
    return bad


def check_relocatable(root: Path) -> list[str]:
    problems = []
    for p in sorted(root.rglob("*")):
        if is_macho(p):
            problems += [f"{p.relative_to(root)}: {ref}" for ref in bad_links(p)]
    return problems


def prune_language_modules(tree: Path) -> list[Path]:
    """Delete the PL/Perl, PL/Python and PL/Tcl modules and their extension files."""
    pruned = []
    for sub in (tree / "lib" / "postgresql", tree / "share" / "postgresql" / "extension"):
        for p in sorted(sub.iterdir()):
            if any(m in p.name for m in PRUNED_MARKERS):
                p.unlink()
                pruned.append(p)
    return pruned


def unpack(archive: Path, work: Path) -> Path:
    """Unpack the jar's inner .txz to work/tree and return that directory."""
    with zipfile.ZipFile(archive) as jar:
        inner = [n for n in jar.namelist() if n.endswith(".txz")]
        if len(inner) != 1:
            raise SystemExit(f"expected one .txz in the jar, found {inner}")
        txz = work / "postgres.txz"
        with jar.open(inner[0]) as src, txz.open("wb") as dst:
            shutil.copyfileobj(src, dst)
    tree = work / "tree"
    tree.mkdir()
    with tarfile.open(txz, "r:xz") as tar:
        tar.extractall(tree, filter="data")  # refuses absolute paths and escapes
    for sub in ("bin", "lib", "share"):
        if not (tree / sub).is_dir():
            raise SystemExit(f"archive has no {sub}/ directory")
    return tree


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dest", type=Path, default=REPO_ROOT / "postgres")
    args = ap.parse_args(argv)
    lock = json.loads(LOCK_FILE.read_text())

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        archive = work / "postgres.jar"
        print(f"downloading Postgres {lock['version']} from {lock['url']}")
        with urllib.request.urlopen(lock["url"]) as resp, archive.open("wb") as f:
            shutil.copyfileobj(resp, f)
        digest = sha256_of(archive)
        if digest != lock["sha256"]:
            print(f"sha256 mismatch: expected {lock['sha256']}, got {digest}", file=sys.stderr)
            return 1
        print("sha256: ok")
        tree = unpack(archive, work)
        pruned = prune_language_modules(tree)
        print(f"pruned {len(pruned)} PL/Perl, PL/Python and PL/Tcl files")
        problems = check_relocatable(tree)
        if problems:
            print("not relocatable:", file=sys.stderr)
            for line in problems:
                print(f"  {line}", file=sys.stderr)
            return 1
        print("relocatable: ok")
        dest = args.dest.resolve()
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tree), dest)
    print(f"unpacked to {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

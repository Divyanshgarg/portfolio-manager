"""Fetch the pinned, relocatable Postgres 16 binaries the desktop app bundles.

Downloads EDB's official macOS binaries zip named in desktop/postgres.lock.json,
verifies its sha256 before unpacking anything, and extracts only what the app
needs to <dest>/{bin,lib,share}:

- bin/: postgres, initdb, pg_ctl, pg_dump, pg_restore
- lib/: the server's loadable modules (lib/postgresql/*.dylib) and only those
  shared libraries that the kept binaries and modules link, transitively
- share/postgresql/: catalog bootstrap files, timezones, extensions, ...

EDB's binaries already link via @rpath/@loader_path, so nothing is rewritten and
EDB's code signatures stay valid. The only absolute links are the optional
PL/Perl, PL/Python and PL/Tcl modules, which load EDB's "language pack" from
/Library/edb; Ledger uses none of them, so they and their extension files are
dropped. Finally `otool -L` checks every kept Mach-O file and the script exits 1
if any links an absolute path outside /usr/lib and /System.

Usage: python scripts/fetch_postgres.py [--dest postgres] [--cache-dir DIR]

With --cache-dir the zip is kept in DIR and reused while its sha256 still matches the
lock file, so repeated builds (and CI, which caches DIR) skip the download.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCK_FILE = REPO_ROOT / "desktop" / "postgres.lock.json"

ARCHIVE_ROOT = "pgsql"
KEEP_BINS = ("postgres", "initdb", "pg_ctl", "pg_dump", "pg_restore")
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


def linked(path: Path) -> list[str]:
    """Every dylib reference `otool -L` reports, deduplicated across architectures."""
    out = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True, check=True)
    refs: list[str] = []
    for line in out.stdout.splitlines():
        if not line.startswith("\t"):
            continue  # the file name / "(architecture x)" headers
        ref = line.strip().split(" (compatibility", 1)[0]
        if ref not in refs:
            refs.append(ref)
    return refs


def bad_links(path: Path) -> list[str]:
    """Absolute dylib references outside the system locations."""
    return [r for r in linked(path) if r.startswith("/") and not r.startswith(ALLOWED_ABSOLUTE)]


def check_relocatable(root: Path) -> list[str]:
    problems = []
    for p in sorted(root.rglob("*")):
        if is_macho(p):
            problems += [f"{p.relative_to(root)}: {ref}" for ref in bad_links(p)]
    return problems


def wanted(rel: PurePosixPath) -> bool:
    parts = rel.parts
    if not parts or any(m in rel.name for m in PRUNED_MARKERS):
        return False
    if parts[0] == "bin":
        return len(parts) == 2 and parts[1] in KEEP_BINS
    if parts[0] == "lib":
        # top-level shared libs (pruned to what's linked later) and server modules
        return rel.suffix == ".dylib" and (
            len(parts) == 2 or (len(parts) == 3 and parts[1] == "postgresql")
        )
    return parts[0] == "share" and len(parts) > 2 and parts[1] == "postgresql"


def extract(archive: Path, tree: Path) -> None:
    """Extract the wanted regular files from the zip, keeping their permission bits."""
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            name = PurePosixPath(info.filename)
            if name.is_absolute() or ".." in name.parts:
                raise SystemExit(f"unsafe path in archive: {info.filename}")
            if info.is_dir() or not name.parts or name.parts[0] != ARCHIVE_ROOT:
                continue
            rel = PurePosixPath(*name.parts[1:])
            if not wanted(rel):
                continue
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise SystemExit(f"unexpected symlink in archive: {info.filename}")
            out = tree.joinpath(*rel.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, out.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            out.chmod(stat.S_IMODE(mode) or 0o644)
    for sub in ("bin", "lib", "share/postgresql"):
        if not (tree / sub).is_dir():
            raise SystemExit(f"archive has no {sub}/ directory")
    missing = [b for b in KEEP_BINS if not (tree / "bin" / b).is_file()]
    if missing:
        raise SystemExit(f"archive lacks {missing}")


def prune_unlinked_libs(tree: Path) -> list[Path]:
    """Delete top-level lib/*.dylib that no kept binary or module links (transitively)."""
    lib = tree / "lib"
    todo = [p for p in (tree / "bin").iterdir()] + sorted((lib / "postgresql").glob("*.dylib"))
    needed: set[str] = set()
    while todo:
        for ref in linked(todo.pop()):
            if ref.startswith(("@rpath/", "@loader_path/", "@executable_path/")):
                name = ref.rsplit("/", 1)[1]
                if name not in needed and (lib / name).is_file():
                    needed.add(name)
                    todo.append(lib / name)
    pruned = [p for p in sorted(lib.glob("*.dylib")) if p.name not in needed]
    for p in pruned:
        p.unlink()
    return pruned


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dest", type=Path, default=REPO_ROOT / "postgres")
    ap.add_argument("--cache-dir", type=Path, help="keep and reuse the downloaded zip here")
    args = ap.parse_args(argv)
    lock = json.loads(LOCK_FILE.read_text())

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        archive = work / "postgres.zip"
        cached = args.cache_dir / PurePosixPath(lock["url"]).name if args.cache_dir else None
        reused = bool(cached and cached.is_file() and sha256_of(cached) == lock["sha256"])
        if reused:
            print(f"using cached {cached}")
            shutil.copyfile(cached, archive)
        else:
            print(f"downloading Postgres {lock['version']} from {lock['url']}")
            with urllib.request.urlopen(lock["url"]) as resp, archive.open("wb") as f:
                shutil.copyfileobj(resp, f)
        digest = sha256_of(archive)
        if digest != lock["sha256"]:
            print(f"sha256 mismatch: expected {lock['sha256']}, got {digest}", file=sys.stderr)
            return 1
        print("sha256: ok")
        if cached and not reused:
            cached.parent.mkdir(parents=True, exist_ok=True)
            partial = cached.with_name(cached.name + ".partial")
            shutil.copyfile(archive, partial)
            partial.replace(cached)  # only a verified zip ever lands under its real name
        tree = work / "tree"
        extract(archive, tree)
        pruned = prune_unlinked_libs(tree)
        print(f"kept {', '.join(KEEP_BINS)}; dropped {len(pruned)} unlinked libraries")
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

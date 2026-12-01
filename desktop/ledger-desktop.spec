# PyInstaller spec for the desktop sidecar: `pyinstaller desktop/ledger-desktop.spec --noconfirm`.
#
# One-dir build at dist/ledger-desktop/. Bundled resources sit under _internal/ (sys._MEIPASS)
# at the same relative paths as in the repo, so ledger.desktop.paths.resource_dir() finds them:
#   frontend/dist/**, backend/alembic/**, postgres/{bin,lib,share}/**
#
# The Postgres tree is copied in byte for byte *after* COLLECT, outside PyInstaller's TOCs.
# PyInstaller reclassifies Mach-O files found in `datas` as binaries and then thins them to
# target_arch and ad-hoc re-signs them, which would replace EDB's hardened-runtime (Team ID)
# signatures. Build prerequisites: `npm run build` in frontend/ and `scripts/fetch_postgres.py`.
import shutil
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

REPO = Path(SPECPATH).resolve().parent  # noqa: F821  (SPECPATH is injected by PyInstaller)


def _require(path: Path, hint: str) -> Path:
    if not path.exists():
        raise SystemExit(f"missing {path} - {hint}")
    return path


def _tree(src: Path, dest: str) -> list[tuple[str, str]]:
    """Every file under src as (file, dest dir), skipping bytecode caches."""
    out = []
    for f in sorted(src.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
            out.append((str(f), str(Path(dest) / f.parent.relative_to(src))))
    return out


frontend = _require(REPO / "frontend" / "dist" / "index.html", "run `npm run build` in frontend/")
postgres = _require(REPO / "postgres" / "bin" / "postgres", "run scripts/fetch_postgres.py")

datas = (
    _tree(REPO / "frontend" / "dist", "frontend/dist")
    + _tree(REPO / "backend" / "alembic", "backend/alembic")
)

# The alembic migration scripts are loaded from files at runtime, so nothing the analyser
# sees imports what env.py needs (ledger.models, ledger.config); collect the whole package.
hiddenimports = collect_submodules("ledger")

a = Analysis(  # noqa: F821
    [str(REPO / "desktop" / "entry.py")],
    pathex=[str(REPO / "backend" / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ledger-desktop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="arm64",
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ledger-desktop",
)

# sys._MEIPASS of a one-dir build is the contents directory (default "_internal").
internal = Path(coll.name) / "_internal"
for part in ("bin", "lib", "share"):
    shutil.copytree(REPO / "postgres" / part, internal / "postgres" / part, symlinks=True)

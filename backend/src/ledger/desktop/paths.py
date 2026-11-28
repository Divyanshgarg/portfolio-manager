"""Where the desktop app keeps its data and finds its bundled resources."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    root: Path
    pgdata: Path
    backups: Path
    logs: Path
    config_file: Path


def app_paths(root: Path | None = None) -> AppPaths:
    """Resolve the data folder and create it (pgdata is left to initdb)."""
    if root is None:
        env = os.environ.get("LEDGER_HOME")
        root = Path(env) if env else Path.home() / "Library" / "Application Support" / "Ledger"
    paths = AppPaths(
        root=root,
        pgdata=root / "pgdata",
        backups=root / "backups",
        logs=root / "logs",
        config_file=root / "config.json",
    )
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.backups.mkdir(exist_ok=True)
    paths.logs.mkdir(exist_ok=True)
    return paths


def resource_dir() -> Path:
    """Bundled resources: PyInstaller's extraction dir when frozen, else the repo root."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    # backend/src/ledger/desktop/paths.py -> repo root is four levels above the package dir
    return Path(__file__).resolve().parents[4]

#!/usr/bin/env bash
# Build the Mac app: frontend, Postgres, the PyInstaller sidecar, its smoke test, then the
# Tauri shell as Ledger.app and a .dmg. Ends by checking that the bundled sidecar tree is
# byte-identical to dist/ledger-desktop and that EDB's signature on postgres is intact.
#
# Needs: npm, cargo, the Tauri CLI, and .venv with the desktop extra
# (.venv/bin/pip install -c constraints.txt -e '.[desktop]').
#
#   TAURI_CLI       command that runs the Tauri CLI (default: "cargo tauri")
#   LEDGER_PG_CACHE where the Postgres zip is kept between builds (default: build/postgres-cache)
#   LEDGER_INSTALL  1 copies the verified Ledger.app into /Applications, replacing any
#                   older copy; 0 skips it (default: 1, or 0 when $CI is set)
set -euo pipefail
cd "$(dirname "$0")/.."

PY=.venv/bin/python
TAURI_CLI=${TAURI_CLI:-cargo tauri}
PG_CACHE=${LEDGER_PG_CACHE:-build/postgres-cache}
if [ -n "${CI:-}" ]; then INSTALL=${LEDGER_INSTALL:-0}; else INSTALL=${LEDGER_INSTALL:-1}; fi
INSTALLED=/Applications/Ledger.app
SIDECAR=dist/ledger-desktop
BUNDLE=desktop/src-tauri/target/release/bundle
APP=$BUNDLE/macos/Ledger.app
BUNDLED=$APP/Contents/Resources/ledger-desktop

die() { echo "build_app: $*" >&2; exit 1; }
step() { echo; echo "==> $*"; }

[ "$(uname -s)" = Darwin ] || die "the Mac app builds on macOS only"
command -v npm >/dev/null || die "npm not found; install Node.js (22 or later)"
command -v cargo >/dev/null || die "cargo not found; install Rust (https://rustup.rs) and put cargo on PATH"
# shellcheck disable=SC2086  # TAURI_CLI may be a command plus arguments, e.g. "cargo tauri"
$TAURI_CLI --version >/dev/null 2>&1 \
  || die "'$TAURI_CLI' does not run; install it with: cargo install tauri-cli --version '^2' --locked"
[ -x "$PY" ] || die "no $PY; create the virtualenv first (see README)"
[ -x .venv/bin/pyinstaller ] \
  || die "PyInstaller missing; run: .venv/bin/pip install -c constraints.txt -e '.[desktop]'"

step "frontend"
[ -d frontend/node_modules ] || (cd frontend && npm ci)
(cd frontend && npm run build)

step "postgres"
$PY scripts/fetch_postgres.py --cache-dir "$PG_CACHE"

step "sidecar (PyInstaller)"
.venv/bin/pyinstaller desktop/ledger-desktop.spec --noconfirm
$PY scripts/smoke_sidecar.py "$SIDECAR/ledger-desktop"

step "app and dmg (Tauri)"
rm -rf "$BUNDLE/macos" "$BUNDLE/dmg"
# shellcheck disable=SC2086
(cd desktop/src-tauri && $TAURI_CLI build --bundles app,dmg)

shopt -s nullglob
dmgs=("$BUNDLE"/dmg/*.dmg)
[ "${#dmgs[@]}" -eq 1 ] || die "expected one .dmg in $BUNDLE/dmg, found ${#dmgs[@]}"
dmg=${dmgs[0]}

step "verify the bundle"
# The sidecar tree (EDB-signed Postgres, PyInstaller's files and symlinks) must arrive
# untouched, both in Ledger.app and in the copy of it inside the .dmg.
links() { find "$1" -type l | sed "s|^$1||" | sort; }
verify() {  # verify <Ledger.app>
  local bundled=$1/Contents/Resources/ledger-desktop
  local out
  # diff follows symlinks, and calls the framework's self-referencing links loops (harmless).
  if ! out=$(diff -r "$SIDECAR" "$bundled" 2>&1); then
    grep -v 'Directory loop detected' <<<"$out" >&2 || true
    die "$bundled differs from $SIDECAR"
  fi
  [ "$(links "$SIDECAR")" = "$(links "$bundled")" ] \
    || die "symlinks in $bundled differ from $SIDECAR (were they copied as files?)"
  codesign -v "$bundled/_internal/postgres/bin/postgres" \
    || die "the postgres in $bundled no longer carries a valid signature"
  # Tauri signs ad hoc (signingIdentity "-"): the shell binary and the bundle's seal only.
  codesign --verify --strict "$1" || die "$1 does not verify; its ad-hoc seal is broken"
  echo "ok: $bundled matches $SIDECAR; postgres signature valid; app seal valid"
}
verify "$APP"
mnt=$(mktemp -d "${TMPDIR:-/tmp}/ledger-dmg.XXXXXX")
hdiutil attach -nobrowse -readonly -noautoopen -mountpoint "$mnt" "$dmg" >/dev/null
trap 'hdiutil detach -quiet "$mnt" 2>/dev/null || true; rmdir "$mnt" 2>/dev/null || true' EXIT
verify "$mnt/Ledger.app"
hdiutil detach -quiet "$mnt"
trap - EXIT
rmdir "$mnt"

if [ "$INSTALL" = 1 ]; then
  step "install to $INSTALLED"
  # Replacing the bundle under a running app would leave it reading half-old files.
  if pgrep -f "^$INSTALLED/" >/dev/null; then
    die "Ledger is running from $INSTALLED; quit it and run make app again (or LEDGER_INSTALL=0)"
  fi
  # Copy beside the old app, verify, then swap, so a failed copy never leaves a broken
  # Ledger.app behind. ditto keeps the sidecar's symlinks and signatures as they are.
  stage=$(mktemp -d "$(dirname "$INSTALLED")/.ledger-install.XXXXXX")
  trap 'rm -rf "$stage"' EXIT
  ditto "$APP" "$stage/Ledger.app"
  verify "$stage/Ledger.app"
  rm -rf "$INSTALLED"
  mv "$stage/Ledger.app" "$INSTALLED"
  rmdir "$stage"
  trap - EXIT
  mdimport "$INSTALLED" 2>/dev/null || true  # so Spotlight lists it right away
  echo "installed: $INSTALLED"
fi

echo
echo "dmg: $dmg ($(du -h "$dmg" | cut -f1))"

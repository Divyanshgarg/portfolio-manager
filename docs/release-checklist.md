# Mac app release checklist

Walk this by hand on an Apple silicon Mac before pushing a `v*` tag. Each item says
what to do and what you should see. Anything that does not match is a deviation:
write it under "Deviations" at the bottom with the date and version, and fix it (or
decide, in writing, why it can ship) before tagging.

## Before you start

- Bump `version` in `desktop/src-tauri/tauri.conf.json` to the tag you will push,
  without the `v` (tag `v0.2.0-rc1` needs `"version": "0.2.0-rc1"`).
  **Expected:** the CI `release` job refuses to run on a tag that does not match.
- `LEDGER_INSTALL=0 make app` (leaves the `/Applications` copy alone).
  **Expected:** `smoke: ok`, two `ok: ... matches dist/ledger-desktop; postgres
  signature valid; app seal valid` lines (one for `Ledger.app`, one for the copy
  inside the `.dmg`),
  and a last line `dmg: desktop/src-tauri/target/release/bundle/dmg/Ledger_<version>_aarch64.dmg (<size>)`.
- Keep the previous release's `.dmg` at hand for the upgrade item.

### Testing without touching your real data

The app keeps its data in `~/Library/Application Support/Ledger/` unless
`LEDGER_HOME` says otherwise. To walk this list on a Mac that already holds real
data, use a scratch home and a scratch copy of the app instead of `/Applications`:

```bash
T=$(mktemp -d /tmp/ledger-check.XXXX)
ditto desktop/src-tauri/target/release/bundle/macos/Ledger.app "$T/Ledger.app"
open -n --env LEDGER_HOME="$T/home" "$T/Ledger.app"
```

`open -n --env` hands `LEDGER_HOME` to the app, which passes it to its sidecar.
Wherever a step below says "the data folder", read `$T/home`. Ledger is single
instance: quit it before opening it on a different `LEDGER_HOME`, or the second open
only brings the first window forward.
After every item, quit the app and check that nothing is left running:
`pgrep -fl postgres` shows no process whose `-D` is in the data folder.

## The checks

1. **Fresh install on a clean `LEDGER_HOME`.** Start with an empty or absent data
   folder, install the `.dmg` (or use the scratch copy above) and open the app.
   **Expected:** "Starting Ledger…", then the dashboard, empty. The data folder now
   holds `pgdata/`, `config.json` (mode `0600`), `logs/api.log`, `logs/postgres.log`
   and an empty `backups/` (there is nothing to back up on the very first launch; the
   next launch writes `daily-<today>.dump`). `logs/api.log` shows
   `ready on http://127.0.0.1:N/`. The first open after an install can take ~30 s
   while macOS checks the bundled binaries; the window only says "Ledger is taking too
   long to start" after 60 s, and still opens if the start finishes later.
   For a downloaded `.dmg`, also check the first open of the quarantined app: it is
   refused until you use right-click → Open (macOS 13–14), System Settings → Privacy
   & Security → Open Anyway (macOS 15 and later), or the README's `xattr` command.
   It must never say the app "is damaged".

2. **Upgrade over the previous version, with data.** Install the previous release,
   open it, add an account and a transaction (or import a dump), quit. Install the
   new `.dmg` over it and open it.
   **Expected:** the app opens with the same data. If the new version changes the
   schema, `backups/pre-upgrade-<old revision>.dump` appears and `logs/api.log`
   records the upgrade; with no schema change, no pre-upgrade backup is written.
   Without an older build at hand, take the data folder of a scratch install, start
   its cluster by hand and run `alembic downgrade d3b2e4f5a6c7` against it (a
   downgrade, not a stamp: a stamp keeps the newer columns and the upgrade then
   fails), then open the new app on it: `pre-upgrade-d3b2e4f5a6c7.dump` must appear
   and the data must be intact.

3. **Force-quit, then relaunch.** With the app open, force-quit it (⌥⌘⎋, or
   `kill -9` the `ledger-shell` process). Then open it again.
   **Expected:** within a few seconds of the force-quit the sidecar notices its
   parent is gone (`shutting down: parent N exited` in `logs/api.log`) and stops
   Postgres (`pgrep` is clean). The relaunch starts normally, with the
   same data. If a sidecar or Postgres had been killed too, the relaunch recovers the
   stale `postmaster.pid` and still starts.

4. **Delete the app and reinstall.** Quit, move `Ledger.app` to the Bin, empty it,
   install the `.dmg` again and open it.
   **Expected:** all the data is still there; the data folder was never touched.

5. **Open it twice.** With the app open, open it again from Finder or the Dock (or
   run `open -n` on it again).
   **Expected:** no second window and no second sidecar; the existing window comes to
   the front (unminimized if it was minimized). `pgrep -f "desktop run"` shows one
   sidecar.

6. **Offline launch.** Turn Wi-Fi off (or unplug the network) and open the app.
   **Expected:** the app opens normally from local data. The launch-time price
   refresh fails quietly: the dashboard's price status shows the failure, and
   `logs/api.log` records `launch price refresh done: 0 prices written, N failures`.
   Pressing *Refresh prices* reports that the sources could not be reached; it can
   take a minute or more, because it walks each missing day. Nothing crashes. Turn
   the network back on.

7. **Import a real Docker dump.** From the repo, with the Docker Postgres up:
   `docker compose exec -T db pg_dump -U ledger -Fc ledger > ledger.dump`. Quit the
   app, start from an empty data folder, and run
   `<Ledger.app>/Contents/Resources/ledger-desktop/ledger-desktop desktop import-dump ledger.dump`
   (with `LEDGER_HOME` set to the scratch folder if you are using one).
   **Expected:** it prints `imported transactions=N valuation_rows=M`, with N equal to
   `SELECT count(*) FROM transactions` in the Docker database. The app then opens on
   that data: same holdings, same transactions. Running the import a second time is
   refused with "The app already has data; import refused." and changes nothing.

8. **The frozen app's own tools work.** These run the binaries inside the bundle, so
   they catch anything PyInstaller or the bundler left out.
   - `import-dump` as in item 7, from the bundle, not from `.venv`.
   - The daily backup: after a launch, `backups/daily-<today>.dump` exists and is
     non-empty, and `logs/api.log` has no `daily backup failed` line.
   - The backup restores: `<Ledger.app>/Contents/Resources/ledger-desktop/_internal/postgres/bin/pg_restore --list backups/daily-<today>.dump`
     lists the tables.
   **Expected:** all three succeed.

9. **Restore a backup by hand** (the README's steps). Quit, move `pgdata` aside, run
   `import-dump` on `backups/daily-<today>.dump`, open the app.
   **Expected:** the app shows the data as it was when the backup was taken.

10. **Quit cleanly.** ⌘Q, closing the window, and quitting from the Dock.
    **Expected:** the window closes within a few seconds, `logs/api.log` ends with
    `sidecar stopped`, there is no `pgdata/postmaster.pid`, and `pgrep -fl postgres`
    shows nothing from the data folder.

## Deviations

Record each as: date, version, item, what happened, and what was done about it.

### 2026-11-28, 0.1.0 (first walk, before the first release)

Walked on this Mac with scratch copies of the app and scratch `LEDGER_HOME`s, never
`/Applications` or the real data folder.

- **Before you start / item 1: the app's signature.** The first build had only the
  linker's ad-hoc signature on `ledger-shell` and no sealed resources, so
  `syspolicy_check distribution` failed with "Code has no resources but signature
  indicates they must be present". That is what makes a downloaded app "damaged",
  which right-click → Open cannot get past. Fixed: `tauri.conf.json` now signs ad hoc
  (`signingIdentity: "-"`). Tauri signs only `ledger-shell` and the bundle's seal,
  never the sidecar tree, and `make app` checks the seal, the tree and EDB's
  signature. The remaining failure is the missing notarization, expected for an
  unsigned build.
- **Before you start: the smoke test's timeout.** `smoke_sidecar.py` waited 30 s for
  the sidecar, and its first run after a fresh PyInstaller build took 30.2 s and
  31.0 s. Raised to 60 s, the same as the shell.
- **Item 1:** no daily backup on the very first launch (the database is empty).
  This is by design; the expected result was corrected. The Gatekeeper dialogs for a
  quarantined download were not clicked through (they need a person at the screen).
  Only the `xattr -dr` command was checked, and it removes the quarantine.
- **Item 2:** no previous release exists yet. Simulated by running `alembic downgrade
  d3b2e4f5a6c7` on a copy holding imported data, then opening the new app:
  `pre-upgrade-d3b2e4f5a6c7.dump` appeared and all 10 transactions were intact. A
  downgrade, not a stamp, so the schema really is the older one.
- **Item 6:** run without turning the network off, by opening the app with
  `HTTP(S)_PROXY` pointed at a closed local port. The app opened in 2 s, and the
  launch refresh recorded 15 failures. *Refresh prices* returned after 91 s with the
  failures listed. That is slow but correct; it is noted for a later fix.
- **Item 7:** the dump came from a throwaway `postgres:16-alpine` container (the
  compose file's image) seeded with the demo, via `docker exec ... pg_dump -Fc`, not
  from the real dev database.
- **Item 10:** quit was tested by the quit Apple event (what ⌘Q and the Dock's Quit
  send) and by force-quit. Closing the window was verified in the Task 10 shell
  checks, not again here.
- **README:** the import command pointed at `Contents/MacOS/ledger-desktop`. The
  sidecar is at `Contents/Resources/ledger-desktop/ledger-desktop`; fixed.

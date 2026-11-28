# Ship-Ready Baseline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Merge the finished Phase 1–2c work into `main`, publish it to a public GitHub repo after a personal-data audit, run every test suite in CI, and close the seven Phase 2c review follow-ups plus a UI pass.

**Architecture:** No new subsystems. Small fixes in the existing layers: frontend formatting and components, a FastAPI exception handler, the price-fetch router and report, and the CLI. CI is GitHub Actions with a Postgres 16 service container.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Typer, pytest; React 19, TypeScript, Vitest, Testing Library, MSW, Playwright; GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-11-28-mac-desktop-app-design.md` §6 and §10 (Part 2, packaging, is in `2026-11-28-mac-desktop-packaging.md`).

## Global Constraints

- Decimal only for money and quantities. Values cross the wire as strings; the frontend formats them with `BigInt` (`frontend/src/lib/money.ts`), never a JS number.
- The ledger stays append-only. Nothing here edits or deletes a transaction.
- `domain/` is not touched.
- Every API schema change is followed by `make openapi`, and the regenerated `frontend/src/api/openapi.json` + `schema.d.ts` are committed. `backend/tests/api/test_openapi_snapshot.py` must pass.
- `make dev`, `make test` and `make e2e` keep working unchanged.
- The repo is pushed only after the owner approves the audit report (spec §10). Never push without that go-ahead.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A price string with more than 4 decimals or none at all** (for example `"812.3456789"` or `"1500"`): it renders at 4 or 2 places respectively and never throws. → Task 3 tests.
2. **A dialog with only one focusable element, or a field that is disabled:** Tab still stays inside the dialog and never lands on a disabled control. → Task 4 tests.
3. **A genuine data error that happens to be a unique violation** (duplicate `external_ref`): it keeps its existing specific 409 message, and isn't replaced by the generic "try again". → Task 5 tests.
4. **A fetch that both stores prices and hits an oversell during the rebuild:** the stored prices stay and the report says what failed. The response is 200, not 500. → Task 6 tests.
5. **A fetch report with warnings but no failures:** the dashboard shows the warnings in the "warning" tone, and the CLI exits 0. → Task 7 tests.

---

### Task 1: Merge into `main`

**Files:** none (git only)

- [ ] **Step 1: Confirm the branches form one line**

Run: `git merge-base --is-ancestor main phase-1-ledger-foundation && git merge-base --is-ancestor phase-1-ledger-foundation phase-2c-frontend-v1 && echo LINEAR`
Expected: `LINEAR`. If it isn't printed, stop and report back. Don't merge with a merge commit.

- [ ] **Step 2: Commit the spec and these plans on `phase-2c-frontend-v1`**

```bash
git add docs/superpowers/specs/2026-11-28-mac-desktop-app-design.md docs/superpowers/plans/2026-11-28-*.md
git commit -m "Add the Mac app design and the baseline and packaging plans"
```

- [ ] **Step 3: Fast-forward `main`**

Run: `git switch main && git merge --ff-only phase-2c-frontend-v1`
Expected: `Fast-forward`, and `git log -1 --oneline` shows the commit from Step 2.

- [ ] **Step 4: Run the full suite on `main`**

Run: `make test && make e2e`
Expected: 431 backend tests pass; frontend lint, typecheck and 215 tests pass; e2e 2 passed (per project).

Every later task branches from `main` (`git switch -c <task-branch>`) and fast-forwards back after review.

---

### Task 2: Personal-data audit and GitHub remote

**Files:**
- Create: `docs/audit/2026-11-28-history-audit.md`
- Modify: `.gitignore` (only if the audit finds untracked secrets patterns missing)

- [ ] **Step 1: Search every commit for secrets and personal data**

Run each command and record the hits in the audit file:
- `git log --all --name-only --format= | sort -u | grep -Ei '\.env$|\.dump$|\.sql$|backups/|\.csv$|\.xlsx?$'` (files that should never have been committed)
- `git grep -nIE 'password|secret|token|api[_-]?key' $(git rev-list --all) -- ':!*.lock' ':!frontend/package-lock.json'` (credentials). The only expected hit is the dev default `change-me-locally` in `backend/src/ledger/config.py` and `.env.example`.
- `git grep -nIE '\b[A-Z]{5}[0-9]{4}[A-Z]\b|\b[0-9]{9,18}\b' $(git rev-list --all) -- backend scripts docs` (PAN-shaped strings and long account-number-shaped digit runs). Classify each hit as an ISIN or scheme code, a test value, or personal data.
- `git log --all --format='%an <%ae>' | sort -u` (author identities that will become public).

- [ ] **Step 2: Write `docs/audit/2026-11-28-history-audit.md`**

Sections: *What was searched* (the commands above), *Findings* (one row per hit: commit, path, classification), *Verdict* ("clean" or a list of rewrites needed), *Author identities that will be public*.

- [ ] **Step 3: Stop and report to the owner**

Send the owner the verdict and the author identities, and ask for the go-ahead to push publicly. **Don't continue this task until the owner says yes.** If anything needs rewriting, propose the exact `git filter-repo` command and run it only after they approve.

- [ ] **Step 4: Create the public repo and push (after approval)**

Run: `gh repo create portfolio-manager --public --source . --remote origin --description "Personal portfolio ledger: exact-decimal FIFO, NSE/AMFI prices, React UI"` then `git push -u origin main`
Expected: `gh repo view --web` opens the repo, and `main` is the default branch. Don't push the phase branches.

- [ ] **Step 5: Commit the audit report**

```bash
git add docs/audit/2026-11-28-history-audit.md
git commit -m "Record the history audit done before publishing"
git push
```

---

### Task 3: Show prices at their source precision

**Files:**
- Modify: `frontend/src/lib/money.ts` (add `formatPrice`)
- Modify: `frontend/src/pages/Holdings.tsx:24`, `frontend/src/pages/Instrument.tsx:55`, `frontend/src/pages/instrument/PriceChart.tsx:18`, `frontend/src/lib/txn.ts:11`, `frontend/src/pages/holdings/LotsTable.tsx:28`
- Test: `frontend/tests/lib/money.test.ts`, `frontend/tests/pages/holdings.test.tsx`

**Interfaces:**
- Produces: `formatPrice(value: string | null | undefined): string`, exported from `lib/money.ts`. It's `formatINR` with `places = clamp(scale(value), 2, 4)`, where `scale` is the number of digits after the point as received.

- [ ] **Step 1: Write the failing tests** in `money.test.ts`

```ts
describe("formatPrice", () => {
  it("keeps a NAV's four decimals", () => expect(formatPrice("812.3456")).toBe("₹812.3456"));
  it("keeps three decimals as three", () => expect(formatPrice("10.125")).toBe("₹10.125"));
  it("pads a whole price to two", () => expect(formatPrice("1500")).toBe("₹1,500.00"));
  it("pads one decimal to two", () => expect(formatPrice("1500.5")).toBe("₹1,500.50"));
  it("rounds beyond four, half up", () => expect(formatPrice("812.34565")).toBe("₹812.3457"));
  it("groups lakhs", () => expect(formatPrice("123456.7891")).toBe("₹1,23,456.7891"));
  it("shows a dash for null", () => expect(formatPrice(null)).toBe("—"));
});
```

In `holdings.test.tsx`, add a test that a mutual-fund holding whose fixture `price` is `"45.6789"` shows `₹45.6789 on` in its price line. Add the fixture to `tests/msw/fixtures.ts` if none has 4 dp.

- [ ] **Step 2: Run them and see them fail**

Run: `cd frontend && npx vitest run tests/lib/money.test.ts tests/pages/holdings.test.tsx`
Expected: FAIL, `formatPrice is not a function` / not exported.

- [ ] **Step 3: Implement `formatPrice` and use it at the five call sites**

Use it for prices, NAVs, closes and per-unit cost. Totals and gains stay on `formatINR`.

- [ ] **Step 4: Run the frontend suite**

Run: `cd frontend && npm run lint && npm run typecheck && npm test`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src frontend/tests
git commit -m "Show prices and NAVs at the precision their source gives"
```

---

### Task 4: Trap focus in the dialog

**Files:**
- Modify: `frontend/src/components/Dialog.tsx`
- Test: `frontend/tests/components/components.test.tsx`

**Interfaces:**
- `Dialog`'s props are unchanged (`title`, `open`, `onClose`, `children`).

- [ ] **Step 1: Write the failing tests**

```tsx
describe("Dialog focus", () => {
  // Harness: a "Open" button outside; the dialog holds <input aria-label="A"/>,
  // <input aria-label="B" disabled/>, <button>Save</button>, plus the built-in Close button.
  it("moves focus into the dialog when it opens", ...);          // first focusable: Close button
  it("wraps Tab from the last control to the first", ...);       // Save → Tab → Close
  it("wraps Shift+Tab from the first control to the last", ...); // Close → Shift+Tab → Save
  it("skips disabled controls", ...);                            // A → Tab → Save (never B)
  it("returns focus to the opener on close", ...);               // Esc → document.activeElement === Open button
  it("keeps Tab inside when only the Close button exists", ...); // Close → Tab → Close
});
```

Each test uses `userEvent.tab()` / `userEvent.tab({ shift: true })` / `userEvent.keyboard("{Escape}")` and asserts on `document.activeElement`.

- [ ] **Step 2: Run them and see them fail**

Run: `cd frontend && npx vitest run tests/components/components.test.tsx`
Expected: the new focus tests FAIL, and the existing Dialog tests still pass.

- [ ] **Step 3: Implement**

- On open, remember `document.activeElement` and focus the first focusable element inside `role="dialog"`.
- On Tab or Shift+Tab, wrap between the first and last focusable elements. The query is `a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])`.
- On close, restore focus to the element remembered on open.

Don't add a dependency.

- [ ] **Step 4: Run the frontend suite and e2e**

Run: `cd frontend && npm test && npm run e2e`
Expected: all pass (the e2e entry form and reversal flows use the dialog).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/Dialog.tsx frontend/tests/components/components.test.tsx
git commit -m "Keep keyboard focus inside an open dialog and return it on close"
```

---

### Task 5: Concurrent writes answer 409, not 500

**Files:**
- Create: `backend/src/ledger/api/errors.py`
- Modify: `backend/src/ledger/api/app.py` (register the handler in `create_app`)
- Test: `backend/tests/api/test_write_conflicts.py`

**Interfaces:**
- Produces: `RETRYABLE_PGCODES: frozenset[str] = frozenset({"40001", "40P01", "23505"})` and `register_db_error_handlers(app: FastAPI) -> None` in `api/errors.py`. The handler catches `sqlalchemy.exc.DBAPIError`. If `getattr(exc.orig, "sqlstate", None)` is in `RETRYABLE_PGCODES`, it returns 409 with `{"detail": "Another change was being saved at the same time. Nothing was saved; try again."}`. Any other error is re-raised so it stays a 500.

- [ ] **Step 1: Write the failing tests**

```python
def test_serialization_failure_is_a_409(client_with_route_raising):
    r = client_with_route_raising(pg_error("40001"))
    assert r.status_code == 409
    assert r.json()["detail"] == "Another change was being saved at the same time. Nothing was saved; try again."

def test_deadlock_is_a_409(client_with_route_raising):
    assert client_with_route_raising(pg_error("40P01")).status_code == 409

def test_unique_violation_mid_rebuild_is_a_409(client_with_route_raising):
    assert client_with_route_raising(pg_error("23505")).status_code == 409

def test_other_database_errors_stay_500(client_with_route_raising):
    assert client_with_route_raising(pg_error("42P01")).status_code == 500

def test_duplicate_external_ref_keeps_its_own_message(client):
    # existing behaviour, from Review Focus 3: post the same external_ref twice
    first = client.post("/transactions", json=buy(external_ref="CN-1"))
    second = client.post("/transactions", json=buy(external_ref="CN-1"))
    assert first.status_code == 201 and second.status_code == 409
    assert "external_ref" in second.json()["detail"]
```

- `pg_error(code)` builds a `sqlalchemy.exc.OperationalError` whose `orig` has a `sqlstate` attribute.
- `client_with_route_raising` builds `create_app()` and adds a test-only route that raises the error. Use `TestClient(app, raise_server_exceptions=False)` so the 500 is observable.
- Reuse the `buy()` helper and the `client` fixture from `test_transactions_api.py`. Move them to `conftest.py` if they're local to that file.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests/api/test_write_conflicts.py -v`
Expected: the first three FAIL with 500.

- [ ] **Step 3: Implement `api/errors.py` and call `register_db_error_handlers(app)` in `create_app`**

- [ ] **Step 4: Run the whole backend suite**

Run: `.venv/bin/pytest`
Expected: all pass. The OpenAPI snapshot doesn't change, because handlers don't alter the schema.

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/api backend/tests/api/test_write_conflicts.py
git commit -m "Answer a write that lost a race with 409 and a retry hint"
```

---

### Task 6: An oversell during the price refresh is reported, not a 500

**Files:**
- Modify: `backend/src/ledger/api/routers/prices.py` (`fetch_prices`)
- Test: `backend/tests/api/test_market_api.py`

**Interfaces:**
- Consumes: `ValuationService.refresh_from(start, today)`, which raises `ledger.domain.fifo.InsufficientQuantity`.
- Produces: on that error, `fetch_prices` rolls back only the rebuild. Prices are already committed day by day. It appends `f"valuations: {exc}"` to `report.failures` and still returns 200.

- [ ] **Step 1: Write the failing test**

```python
def test_an_oversell_found_while_refreshing_is_reported(client, monkeypatch, seeded_prices):
    def boom(self, start, today):
        raise InsufficientQuantity("SELL of 10 INFY on 2026-12-01 exceeds the 5 held")
    monkeypatch.setattr(ValuationService, "refresh_from", boom)
    r = client.post("/prices/fetch")
    assert r.status_code == 200
    body = r.json()
    assert body["prices_written"] > 0
    assert "valuations: SELL of 10 INFY on 2026-12-01 exceeds the 5 held" in body["failures"]
```

Use the module's existing stubbed-adapter fixture for `seeded_prices`, so the fetch writes at least one price with no network.

- [ ] **Step 2: Run it and see it fail**

Run: `.venv/bin/pytest backend/tests/api/test_market_api.py -k oversell -v`
Expected: FAIL, the 500 surfaces as an `InsufficientQuantity` raised from the client.

- [ ] **Step 3: Wrap the `refresh_from` + `commit` in `fetch_prices`, and add the docstring line "An oversell found while rebuilding is reported in failures."**

- [ ] **Step 4: Run the backend suite**

Run: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/api/routers/prices.py backend/tests/api/test_market_api.py
git commit -m "Report an oversell met while refreshing prices instead of failing the fetch"
```

---

### Task 7: Fetch warnings, separate from failures

**Files:**
- Modify: `backend/src/ledger/services/pricing.py` (`FetchReport`, and the OK-with-detail branch at line ~186)
- Modify: `backend/src/ledger/api/schemas.py` (`FetchReportOut`)
- Modify: `backend/src/ledger/cli.py` (`_print_fetch_report`)
- Modify: `frontend/src/pages/dashboard/freshness.ts` (`fetchOutcome`)
- Regenerate: `frontend/src/api/openapi.json`, `frontend/src/api/schema.d.ts` (`make openapi`)
- Modify: `frontend/tests/msw/fixtures.ts` (`fetchReport` gains `warnings: []`)
- Test: `backend/tests/services/test_pricing_service.py` (or the existing service test module), `backend/tests/test_cli.py` (create it if no CLI test module exists), `frontend/tests/pages/freshness.test.ts`

**Interfaces:**
- Produces:
  - `FetchReport.warnings: list[str]` (default empty). A day whose outcome is `OK` but carries a `detail` appends `f"{adapter.source} {day}: {detail}"` to `warnings`, not `failures`.
  - `FetchReportOut.warnings: list[str]`.
  - The CLI prints `WARNING  {w}` for each warning and exits 1 only when `failures` is non-empty.

- [ ] **Step 1: Write the failing tests**

Backend service:

```python
def test_an_ok_day_with_conflicting_index_closes_is_a_warning(service_with_index_conflict):
    report = service_with_index_conflict.fetch_latest()
    assert report.failures == []
    assert report.warnings == ["nse_indices 2026-11-27: conflicting closes for: Nifty 50"]
```

Use the source name the adapter actually reports in place of `nse_indices`, and build the stub from `tests/pricing/samples.py`.

CLI (`typer.testing.CliRunner`, `build_price_service` monkeypatched to return a fixed report):

```python
def test_warnings_alone_exit_zero(runner, report_with(warnings=["nse_indices 2026-11-27: conflicting closes for: Nifty 50"])):
    result = runner.invoke(app, ["prices", "fetch"])
    assert result.exit_code == 0
    assert "WARNING  nse_indices 2026-11-27: conflicting closes for: Nifty 50" in result.output

def test_failures_still_exit_one(runner, report_with(failures=["amfi: timeout"])):
    assert runner.invoke(app, ["prices", "fetch"]).exit_code == 1
```

Frontend:

```ts
it("lists warnings as problems in the warning tone", () => {
  const out = fetchOutcome({ ...report, failures: [], warnings: ["conflicting closes for: Nifty 50"] });
  expect(out.tone).toBe("warning");
  expect(out.problems).toEqual(["conflicting closes for: Nifty 50"]);
});
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests -k "warning or exit" -v` and `cd frontend && npx vitest run tests/pages/freshness.test.ts`
Expected: FAIL, `warnings` doesn't exist.

- [ ] **Step 3: Implement the backend changes, then `make openapi`, then the frontend changes**

In `fetchOutcome`, list `warnings` after `failures` in `problems`.

- [ ] **Step 4: Run both suites**

Run: `make test`
Expected: all pass, including `test_openapi_snapshot`.

- [ ] **Step 5: Commit**

```bash
git add backend frontend/src frontend/tests
git commit -m "Treat conflicting index closes as a warning, not a failed fetch"
```

---

### Task 8: Filter the ledger by every transaction type

**Files:**
- Modify: `frontend/src/lib/enums.ts` (add `TXN_TYPES`)
- Modify: `frontend/src/pages/Transactions.tsx:17`
- Modify: `frontend/src/lib/labels.ts` (only if `txnTypeLabel` lacks a label for any of the 15)
- Test: `frontend/tests/lib/enums.test.ts`, `frontend/tests/pages/transactions.test.tsx`

**Interfaces:**
- Produces: `TXN_TYPES: readonly TxnType[]` in `lib/enums.ts`, in the API's order: `BUY, SELL, DIVIDEND, INTEREST, CONTRIBUTION, WITHDRAWAL, FEE, TAX, SPLIT, BONUS, MERGER_IN, MERGER_OUT, TRANSFER_IN, TRANSFER_OUT, REVALUATION`. The entry form keeps `FORM_TYPES`.

- [ ] **Step 1: Write the failing tests**

- `enums.test.ts`: `TXN_TYPES` equals the `TxnType` enum in `src/api/openapi.json`. Follow the pattern the file already uses for `ACCOUNT_TYPES`.
- `transactions.test.tsx`: the Type filter's options are `["All", ...TXN_TYPES.map(txnTypeLabel)]`, 16 in total, and choosing "Merger in" requests `txn_type=MERGER_IN`. Assert on the MSW request URL.

- [ ] **Step 2: Run them and see them fail**

Run: `cd frontend && npx vitest run tests/lib/enums.test.ts tests/pages/transactions.test.tsx`
Expected: FAIL, `TXN_TYPES` isn't exported, and the filter has 7 options.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the frontend suite**

Run: `cd frontend && npm run lint && npm run typecheck && npm test`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src frontend/tests
git commit -m "Offer every transaction type in the ledger filter"
```

---

### Task 9: GitHub Actions CI

**Files:**
- Create: `.github/workflows/ci.yml`
- Modify: `README.md` (CI badge under the title)

**Interfaces:**
- Consumes: `make test-backend`, `cd frontend && npm run lint && npm run typecheck && npm test`, `make e2e`, `scripts/e2e_db.py`.

- [ ] **Step 1: Write `ci.yml`**

- Triggers: `push` to any branch, and `pull_request`.
- Three jobs on `ubuntu-latest`. Each one checks out the repo, sets up Python 3.12 with pip cache, runs `pip install -e '.[dev]'` into `.venv`, sets up Node from `frontend/package-lock.json` with npm cache, and runs `npm ci`.
  - `backend`: service `postgres:16-alpine` with user `ledger`, password `ledger`, db `ledger`, port 5432 and a health check. Set `DATABASE_URL=postgresql+psycopg://ledger:ledger@localhost:5432/ledger`. Run `.venv/bin/alembic upgrade head`, `.venv/bin/ruff check backend`, then `.venv/bin/pytest`.
  - `frontend`: lint, typecheck and `npm test`.
  - `e2e`: the same Postgres service and env, plus `npx playwright install --with-deps chromium`, then `make e2e`. On failure, upload `frontend/playwright-report/` as an artifact.
- Concurrency group per ref, with `cancel-in-progress: true`.

If the test suite's database guard (`backend/tests/dbsafety.py`) needs a database name or URL shape different from the one above, match what it requires. Don't weaken the guard.

- [ ] **Step 2: Push the branch and watch the run**

Run: `git push -u origin ci` and then `gh run watch`
Expected: all three jobs green.

- [ ] **Step 3: Add the badge**

Add `![CI](https://github.com/<owner>/portfolio-manager/actions/workflows/ci.yml/badge.svg)` to the README, using the real owner from `gh repo view --json owner`.

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/ci.yml README.md
git commit -m "Run the backend, frontend and end-to-end suites in CI"
```

---

### Task 10: Vitest upgrade (non-blocking)

**Files:**
- Modify: `frontend/package.json`, `frontend/package-lock.json`

- [ ] **Step 1: Try the upgrade**

Run: `cd frontend && npm install -D vitest@^5 && npm test && npm audit --omit=optional`
Expected: tests pass, and the dev-only advisories from Phase 2c are gone.

- [ ] **Step 2: Decide**

- If everything passes, commit: `git commit -am "Upgrade Vitest to 5, clearing the dev-only audit advisories"`.
- If it needs more than config tweaks (for example a jsdom or MSW incompatibility), revert with `git checkout frontend/package.json frontend/package-lock.json`. Then add one line under the README's known issues saying why, and commit that instead. This task never blocks the others.

---

### Task 11: UI pass

**Files:**
- Create: `docs/ui-pass/2026-11-28/` (screenshots), `docs/ui-pass/2026-11-28/README.md`
- Modify: whatever screens the pass finds broken (each one is its own commit)

- [ ] **Step 1: Capture the "before" screenshots**

With `make dev` running and the demo seeded (README "Start from cold"), use Playwright to screenshot every route at 1440×900 and at the Pixel 7 size: `/`, `/holdings` (one group expanded), `/instruments/<INFY id>`, `/transactions` (the new-transaction dialog open), `/setup`, and a 404. Save them as `before-<route>-<desktop|phone>.png`.

- [ ] **Step 2: List the defects**

In the pass README, one line per defect: screen, size, what's wrong, and why it's wrong. Typical defects are overflow, clipped text, misaligned numbers, unreadable colours in dark mode, and touch targets under 44px on phone. Anything that's a redesign or a new feature goes under "Out of scope" instead of being fixed.

- [ ] **Step 3: Fix each defect, one commit per defect**

Where a fix is testable (a class or text change on a component), add a Testing Library assertion. Where it's purely visual, the screenshot is the evidence.

- [ ] **Step 4: Capture the "after" screenshots and run all suites**

Recapture the same set as `after-*.png`, then run `make test && make e2e`.
Expected: all pass, and every listed defect has a before/after pair in the README.

- [ ] **Step 5: Commit**

```bash
git add docs/ui-pass
git commit -m "Record the UI pass with before and after screenshots"
```

---

### Task 12: Close out

- [ ] **Step 1: Update the README**

Remove the follow-ups this plan closed from any known-issues text. Add a "CI" line under "Running it".

- [ ] **Step 2: Run everything and push `main`**

Run: `make test && make e2e && git push`
Expected: all green locally and in CI.

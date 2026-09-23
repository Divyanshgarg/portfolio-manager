# Ledger — personal portfolio manager

Phase 1: the transaction ledger and everything derived from it.

The ledger is append-only. Holdings, tax lots and FIFO consumptions are not
stored as facts — they are computed from the transactions and can be rebuilt
at any time. A correction is never an edit; it is a reversing entry, and both
rows stay in the ledger forever.

Phase 1 has no prices, no returns and no tax engine yet. Those are Phases 2–4.

---

## Running it

### Prerequisites

Already installed on this machine:

- **Colima** providing Docker (not Docker Desktop — its download is blocked here)
- **Python 3.12** via Homebrew, with a virtualenv at `.venv/`
- **PostgreSQL 16** running as a container

### Start from cold

```bash
cd ~/Developer/playground/portfolio-manager
colima start                      # only if `docker ps` fails
docker compose up -d --wait       # Postgres on :5432
.venv/bin/alembic upgrade head    # create schema + append-only trigger
.venv/bin/python scripts/seed_demo.py
.venv/bin/uvicorn ledger.api.app:app --port 8000 --reload
```

Then open **<http://127.0.0.1:8000/docs>**.

`--reload` restarts the server when you edit a file, so leave it running while
you poke at the code.

### Stop

```bash
# Ctrl-C the uvicorn process, then:
docker compose down        # add -v to delete the database volume too
```

---

## What to look at

### The interactive API — <http://127.0.0.1:8000/docs>

Swagger UI. Every endpoint has a **Try it out** button that issues a real
request against the running server.

Four things worth trying, because each demonstrates a decision rather than a
feature:

**1. Money crosses the wire as a string.**
`GET /transactions` and look at `gross_amount`. It is `"157575.00"`, quoted —
not `157575.0`. A JSON number is parsed as a float by nearly every client,
which would defeat the exactness the whole stack is built on. Requests are
held to the same rule: post `"quantity": 240.5` (unquoted) and you get a 422.
An integer like `240` is fine — integers carry no fractional imprecision.

**2. The ledger refuses to delete.**
`DELETE /transactions/{id}` returns **405** with a message pointing at the
reverse endpoint. The route exists purely so the refusal explains itself; a
missing route would return 404, which reads as "no such transaction" rather
than "this ledger does not delete".

**3. A correction leaves a trail.**
`POST /transactions/{id}/reverse` books a mirror entry. The original is never
touched. Try reversing the same transaction twice — the second attempt is a
409. Try reversing a reversal — also a 409, because undoing a correction means
booking a fresh entry, not reversing the reversal.

**4. A dividend has an amount but no quantity.**
`POST /transactions` with `"txn_type": "DIVIDEND"`, `"amount": "5000"`,
`"taxes": "500"` and zero quantity/price. It returns `net_amount: "4500.00"` —
TDS reduces what arrives. On a purchase the same fees would be *added* to the
outlay.

### The CLI

```bash
.venv/bin/ledger positions            # holdings derived from the ledger
.venv/bin/ledger recompute            # rebuild all derived state
.venv/bin/ledger recompute --instrument INFY   # just one holding
```

`recompute` is the interesting one. It deletes every tax lot and consumption
and rebuilds them from the transactions alone. Run it twice — the numbers do
not move. That is the property the whole design rests on: if derived state is
ever wrong, you throw it away and recompute.

`positions` never touches the derived tables; it replays the ledger live.

### The database

```bash
docker compose exec db psql -U ledger -d ledger
```

```sql
-- the immutable record, including the mistake and its reversal
SELECT txn_type, trade_date, quantity, price, net_amount,
       reverses_txn_id IS NOT NULL AS is_reversal
FROM transactions ORDER BY trade_date, created_at;

-- derived from it: lots, with what remains of each
SELECT instrument_id, acquired_on, original_quantity,
       remaining_quantity, total_cost, is_closed
FROM tax_lots ORDER BY acquired_on;

-- try to cheat. the database refuses.
UPDATE transactions SET quantity = 1;
DELETE FROM transactions;
```

Both of those last two raise
`transactions is append-only: book a reversing entry instead of UPDATE`.
That is a trigger, not application code — nothing can route around it.

---

## The demo data

`scripts/seed_demo.py` loads one Zerodha account and two holdings, chosen so
each entry shows something a plain holdings table could not do.

| What | Why it is there |
|---|---|
| HDFC Bank: 240 @ ₹1,102.40, then 180 @ ₹1,318.60 | two lots at different costs |
| HDFC Bank: sell 300 @ ₹1,542.80 | FIFO spans both lots — the first is consumed whole, the second partially |
| HDFC Bank: ₹5,000 dividend, ₹500 TDS | an amount with no quantity; nets to ₹4,500 |
| Infosys: 150 @ ₹1,050.50, then a 1:2 split | 150 units become 300, cost stays exactly ₹1,57,575 |
| Infosys: a 9,999-unit "fat finger", then its reversal | both rows live in the ledger; neither affects any position |

After seeding, `ledger positions` shows:

```
ZERODHA    HDFCBANK       qty=      120.0000 cost=       158244.00
ZERODHA    INFY           qty=      300.0000 cost=       157575.00
```

420 HDFC Bank bought and 300 sold leaves 120. Infosys is 300 units after the
split, at the same total cost as the 150 units bought — a split changes how
many units you hold, never what you paid.

---

## Running the tests

```bash
.venv/bin/pytest backend/tests -v
```

The suite runs against its own `ledger_test` database, created on first run,
and never touches `ledger`. That matters: the fixtures `TRUNCATE` every table
before each test. A guard refuses to run against any database whose name does
not end in `_test`, so a misconfiguration stops the suite rather than erasing
your data. Point it elsewhere with `TEST_DATABASE_URL`.

---

## Where things live

```
backend/src/ledger/
  domain/        pure financial logic — no database, network, clock or config
    money.py     Decimal quantization; rejects float and non-finite input
    fifo.py      FIFO lot matching, exact fee allocation
    replay.py    turns the transaction ledger into lots and positions
  models/        SQLAlchemy ORM, all money columns NUMERIC
  repositories/  persistence only, and they never commit
  services/      booking, corrections, recompute
  api/           FastAPI routers
docs/superpowers/
  specs/         the design this was built from
  plans/         the Phase 1 implementation plan
  design/        screen mockups
scripts/
  seed_demo.py   the demo portfolio above
```

The `domain/` layer imports nothing but the standard library. That is what
makes the financial maths testable without a database, and it is worth
preserving.

---

## Troubleshooting

**`docker: Cannot connect to the Docker daemon`** — run `colima start`. This
machine uses Colima; Docker Desktop's installer is blocked here, so do not try
to install it.

**`port 8000 already in use`** — `lsof -ti:8000 | xargs kill`.

**Tests fail with connection refused** — Postgres is not up.
`docker compose up -d --wait`.

**`docker context` points somewhere unexpected** — this machine also has a
`winbox` context for a remote Docker over VPN. `docker context use colima` to
come back.

---

## Known gaps

Recorded honestly rather than discovered later. All are in
`.superpowers/sdd/2026-09-20-phase-1-ledger-foundation/progress.md`, with the
evidence behind each.

- `TRANSFER_IN`/`TRANSFER_OUT` and `MERGER_IN`/`MERGER_OUT` are wired into the
  derivation but untested. A broker-to-broker transfer currently fabricates a
  realized gain and resets the holding period. Booking one is not safe yet.
- A `SPLIT` or `BONUS` booked with no ratio is accepted by the API and then
  breaks `recompute` for that instrument until a reversing entry is booked.
- Negative quantities are accepted and then silently ignored by derivation.
- `apply_corporate_action` has no CLI or API entry point — the demo script
  calls it directly.
- Two lots opened by a single batch-import transaction share a `created_at`
  and so order arbitrarily against each other. Booking one at a time is fine.

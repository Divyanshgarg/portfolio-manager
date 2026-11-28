# History audit before publishing (2026-11-28)

Every commit on every branch was searched before the repository was made public.

## What was searched

| Check | Command |
|---|---|
| Files that should never be committed | `git log --all --name-only --format= \| sort -u \| grep -Ei '\.env$\|\.dump$\|\.sql$\|backups/\|\.csv$\|\.xlsx?$'` |
| Credentials | `git grep -nIE 'password\|secret\|token\|api[_-]?key' $(git rev-list --all)`, excluding lockfiles |
| PAN-shaped strings and account-number-shaped digit runs | `git grep -noIP '\b[A-Z]{5}[0-9]{4}[A-Z]\b\|\b[0-9]{9,18}\b' $(git rev-list --all) -- backend scripts docs` |
| Email addresses | `git grep -nIE '@[a-z]+\.(com\|in)' $(git rev-list --all)` |
| Author and committer identities | `git log --all --format='%an <%ae>%n%cn <%ce>' \| sort -u` |

## Findings

| Check | Result | Classification |
|---|---|---|
| Sensitive files | none ever committed (`.env` and `backups/` have always been git-ignored) | clean |
| Credentials | only the documented local-dev default `change-me-locally`, plus prose such as "access token" and Alembic's "tokens" comment | clean |
| PAN-shaped strings | none | clean |
| Long digit runs | decimal-bound test values (`999999999999996`), Unix timestamps and traded volumes/turnovers in recorded NSE sample files | public market data and test values |
| Holdings | `scripts/seed_demo.py` uses HDFC Bank and Infosys at their real public NSE closes and real bonus dates; no real quantities, accounts or folio numbers | clean |
| Author identity | every commit is authored and committed with a work email address | **rewritten before publishing** |

## Verdict

Clean except the author identity, which was rewritten with `git filter-repo --mailmap` to the owner's chosen public identity before the first push.

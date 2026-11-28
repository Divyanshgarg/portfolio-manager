# UI pass, 2026-11-28

Every route was screenshotted at 1440×900 (light and dark) and on a Pixel 7, before and after the fixes:

```
.venv/bin/python scripts/e2e_db.py serve 8001                      # ledger_e2e, fixture data
cd frontend && VITE_API_TARGET=http://127.0.0.1:8001 npx vite --port 5174
node scripts/ui_pass_screenshots.mjs after docs/ui-pass/2026-11-28  # from the repo root
```

The data is the e2e fixture (one Infosys buy, prices for Infosys and TCS), never the dev database.
Files are `<before|after>-<screen>-<desktop|desktop-dark|phone>.png`. Screens: `dashboard` (`/`),
`holdings` (first holding's lots expanded), `instrument` (`/instruments/INFY`), `ledger`
(`/transactions`), `transactions` (`/transactions` with the New transaction dialog open), `setup`,
and `404` (`/no-such-page`). In the phone shots the fixed tab bar is drawn after the page content
(it would otherwise sit over the middle of a full-page capture), except under the open dialog.
`<before|after>-touch-targets.txt` lists every visible phone control under 44px in either dimension.

**Empty states were not captured.** `scripts/e2e_db.py` always seeds the fixture after its reset,
and there is no reset-to-empty mode; adding one was outside this pass.

Checked and fine: prices at the source's precision (`₹1,020.50` on Holdings and Instrument,
`₹1,000.00` cost per unit), the dialog (focus lands on Close, the phone sheet is capped at 90vh and scrolls),
and the type filter on the ledger (every transaction type is offered).

## Defects

| # | Screen | Size | What was wrong | Why it is wrong | Fix | Before / after |
|---|---|---|---|---|---|---|
| 1 | Instrument | all | The price axis read `₹1.0K` on all five ticks | `compactINR` rounds a ₹1,000–₹1,040 band to one label, so the axis says nothing | `priceTick` (whole rupees, up to 2 decimals) on the price axis; unit test | `before/after-instrument-*` |
| 2 | Dashboard, Instrument | desktop | X-axis labels repeated: `Sep 2026` three times, `Oct 2026` three times | Ticks are days but were printed as months, so labels are ambiguous duplicates | Print the tick's date (`01 Sep 2026`) | `before/after-dashboard-desktop`, `-instrument-desktop` |
| 3 | Dashboard, Instrument | all | The lowest y label (`₹0`, `₹1.0K`) ran into the first x label | Overlapping text | `tickMargin` on the x-axis | `before/after-dashboard-phone`, `-instrument-*` |
| 4 | Instrument | all | Open lots printed the account id (`ZERODHA`); Position above it says `Zerodha` | An internal id shown to the user | Look up the account name; test updated | `before/after-instrument-*` |
| 5 | Instrument | phone | Open lots' numbers ran together (`10₹10,000.00₹1,000.00`) | Numeric columns had no padding | Pad the columns; the table scrolls inside its card instead of overflowing it | `before/after-instrument-phone` |
| 6 | Holdings | desktop | An expanded lots row's square background covered the card's rounded bottom corners | Broken card border | `overflow-hidden` on the group card | `before/after-holdings-desktop*` |
| 7 | 404, empty Holdings, empty Dashboard | dark | Links were `sky-700` on near-black, about 3.4:1 | Below the 4.5:1 text contrast minimum | `dark:text-sky-400`, as Setup already uses; test | `before/after-404-desktop-dark` (the empty states are not captured) |
| 8 | All | phone | Bottom tab links were 40px tall | Under the 44px touch target | `py-3.5`; test | `before/after-touch-targets.txt` |
| 9 | Holdings | phone | The lots toggle was 15×24px | Under 44px, and right beside the instrument link | 44×44 button, negative margins keep the layout; test | `before/after-holdings-phone`, touch targets |
| 10 | Ledger | phone | Reverse was 63×22px | Under 44px, and it starts a destructive flow | 44px tall below `md`; test | `before/after-ledger-phone`, touch targets |
| 11 | Dialogs | phone | Close was 20×32px | Under 44px | 44×44 with negative margin; test | `before/after-transactions-phone`, touch targets |
| 12 | Dashboard, Instrument | phone | Range buttons (1M…All) were 24px tall | Under 44px | 44×44 below `md`; the price chart's legend wraps above them; test | `before/after-dashboard-phone`, `-instrument-phone` |

Each fix is its own commit.

## Out of scope

- **Form controls and text buttons at 32–38px on phone** (filters, dialog fields, Cancel/Save,
  New transaction, Refresh prices, Setup's Add buttons). They pass WCAG's 24px minimum. Bringing them to
  44px means changing the shared field and button sizing everywhere, which is a design decision.
- **Inline text links** (instrument names on Holdings and Setup, the 404 link). They are text in a
  sentence or list; they are not a control row.
- **A card layout for open lots on phone.** The table now scrolls inside its card; a stacked card
  like the Holdings and Ledger lists would be a redesign.
- **The price line's smoothing.** `type="monotone"` draws a curve through three closes; whether a price
  chart should use straight segments is a taste call.
- **An empty-database mode for `scripts/e2e_db.py`**, so empty states can be captured in a later pass.

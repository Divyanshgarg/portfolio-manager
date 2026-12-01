import type { AssetClass, HoldingsPreview as Preview } from "../../api/client";
import { Badge } from "../../components/Badge";
import { Card } from "../../components/Card";
import { SelectField } from "../../components/Field";
import { formatDate } from "../../lib/dates";
import { ASSET_CLASSES } from "../../lib/enums";
import { assetClassLabel } from "../../lib/labels";
import { formatINR, formatPrice, formatQty } from "../../lib/money";

const CLASS_OPTIONS = ASSET_CLASSES.map((c) => ({ value: c, label: assetClassLabel(c) }));
const SHEET_LABELS: Record<string, string> = { equity: "Equity", mf: "Mutual funds" };

function Messages({ items, tone }: { items: string[]; tone: "blocking" | "warning" }) {
  if (items.length === 0) return null;
  const style = tone === "blocking"
    ? "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-200"
    : "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200";
  return (
    <ul role={tone === "blocking" ? "alert" : undefined} aria-label={tone === "blocking" ? "Blocking" : "Warnings"}
      className={`space-y-1 rounded-xl border p-3 text-sm ${style}`}>
      {items.map((m) => <li key={m}>{m}</li>)}
    </ul>
  );
}

export function HoldingsPreview({ preview, committing, onAssetClass, onImport }: {
  preview: Preview;
  committing: boolean;
  onAssetClass: (isin: string, assetClass: AssetClass) => void;
  onImport: () => void;
}) {
  const newInstrument = (isin: string) => preview.new_instruments.find((n) => n.isin === isin);
  const blocked = preview.blocking.length > 0;

  return (
    <div className="space-y-4">
      <Card>
        <p className="text-sm">
          Statement as on <strong>{formatDate(preview.as_of)}</strong> · Zerodha client{" "}
          <strong>{preview.client_id}</strong>
        </p>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          {Object.entries(preview.totals).map(([sheet, total]) =>
            `${SHEET_LABELS[sheet] ?? sheet} cost ${formatINR(total)}`).join(" · ")}
        </p>
      </Card>

      <Messages items={preview.blocking} tone="blocking" />
      <Messages items={preview.warnings} tone="warning" />

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <table aria-label="Holdings" className="w-full text-sm">
          <thead className="text-left text-slate-500">
            <tr>
              <th className="px-3 py-2">Name</th><th className="pr-3">ISIN</th>
              <th className="pr-3 text-right">Quantity</th><th className="pr-3 text-right">Average price</th>
              <th className="pr-3 text-right">Cost</th><th className="px-3" />
            </tr>
          </thead>
          <tbody>
            {preview.holdings.map((h) => (
              <tr key={`${h.sheet}-${h.row_number}`} className="border-t border-slate-100 dark:border-slate-800">
                <td className="px-3 py-2">
                  {newInstrument(h.isin)?.name ?? h.symbol}
                  {h.flags.map((f) => <span key={f} className="ml-2"><Badge tone="warning">{f}</Badge></span>)}
                </td>
                <td className="pr-3 tabular-nums">{h.isin}</td>
                <td className="pr-3 text-right tabular-nums">{formatQty(h.quantity)}</td>
                <td className="pr-3 text-right tabular-nums">{formatPrice(h.average_price)}</td>
                <td className="pr-3 text-right tabular-nums">{formatINR(h.cost)}</td>
                <td className="px-3">
                  <Badge tone={h.instrument_id === null ? "info" : "muted"}>
                    {h.instrument_id === null ? "New" : "Existing"}
                  </Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {preview.new_instruments.length > 0 && (
        <Card title="New instruments">
          <div className="grid gap-3 md:grid-cols-2">
            {preview.new_instruments.map((n) => (
              <div key={n.isin}>
                <SelectField label={`Asset class for ${n.name}`} value={n.asset_class} options={CLASS_OPTIONS}
                  onChange={(e) => onAssetClass(n.isin, e.target.value as AssetClass)} />
                {n.flags.length > 0 && (
                  <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">{n.flags.join(" · ")}</p>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {preview.skipped.length > 0 && (
        <Card title="Skipped rows">
          <ul className="space-y-1 text-sm">
            {preview.skipped.map((s) => (
              <li key={`${s.sheet}-${s.row_number}`}>
                {SHEET_LABELS[s.sheet] ?? s.sheet} row {s.row_number} · {s.symbol}: {s.reason}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="flex justify-end">
        <button type="button" onClick={onImport} disabled={blocked || committing}
          className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">Import</button>
      </div>
    </div>
  );
}

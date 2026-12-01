import { useFetchPrices, useInstruments, useRefreshStatus } from "../../api/queries";
import { errorMessage } from "../../components/States";
import { fetchOutcome } from "./freshness";

export function RefreshPrices() {
  const refresh = useFetchPrices();
  const status = useRefreshStatus();
  // The server's flag covers the desktop app's launch fetch as well as this button.
  const busy = refresh.isPending || (status.data?.running ?? false);
  // This page's own press is newer than whatever the server last reported.
  const report = refresh.data ?? status.data?.last_report ?? null;
  const instruments = useInstruments();
  const names = Object.fromEntries((instruments.data ?? []).map((i) => [i.id, i.name]));
  const outcome = report ? fetchOutcome(report, names) : null;
  return (
    <div className="flex flex-col items-end gap-2">
      <button type="button" onClick={() => refresh.mutate()} disabled={busy}
        className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-60 dark:bg-slate-100 dark:text-slate-900">
        {busy ? "Refreshing…" : "Refresh prices"}
      </button>
      {outcome && (
        <div role="status" className={`max-w-md rounded-lg p-2 text-sm ${outcome.tone === "ok"
          ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"
          : "bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200"}`}>
          <p>{outcome.tone === "warning" && "Warning: "}{outcome.text}</p>
          {outcome.problems.length > 0 && (
            <ul className="mt-1 list-disc pl-5">{outcome.problems.map((p) => <li key={p}>{p}</li>)}</ul>
          )}
        </div>
      )}
      {refresh.isError && <p role="alert" className="text-sm text-rose-700">{errorMessage(refresh.error)}</p>}
    </div>
  );
}

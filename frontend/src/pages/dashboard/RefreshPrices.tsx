import { useFetchPrices, useInstruments, useRefreshStatus } from "../../api/queries";
import { Button } from "../../components/Button";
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
      <Button variant="primary" onClick={() => refresh.mutate()} disabled={busy}>
        {busy ? "Refreshing…" : "Refresh prices"}
      </Button>
      {outcome && (
        <div role="status" className={`max-w-md rounded-[4px] p-2 text-sm border border-line bg-surface-alt ${outcome.tone === "ok"
          ? "text-fg"
          : "text-strong"}`}>
          <p>{outcome.tone === "warning" && "Warning: "}{outcome.text}</p>
          {outcome.problems.length > 0 && (
            <ul className="mt-1 list-disc pl-5">{outcome.problems.map((p) => <li key={p}>{p}</li>)}</ul>
          )}
        </div>
      )}
      {refresh.isError && <p role="alert" className="text-sm text-loss">{errorMessage(refresh.error)}</p>}
    </div>
  );
}

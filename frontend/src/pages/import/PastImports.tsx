import { useState } from "react";
import type { ImportBatch } from "../../api/client";
import { useAccounts, useImports, useUndoImport } from "../../api/queries";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { Dialog } from "../../components/Dialog";
import { EmptyState, ErrorState, Skeleton, errorMessage } from "../../components/States";
import { formatDate } from "../../lib/dates";

function UndoDialog({ batch, onClose }: { batch: ImportBatch | null; onClose: () => void }) {
  const undo = useUndoImport();
  const close = () => { undo.reset(); onClose(); };
  return (
    <Dialog title="Undo import" open={batch !== null} onClose={close}>
      {batch && (
        <div className="space-y-3">
          <p className="text-sm">
            Undo {batch.file_name}? Its {batch.transaction_count} transactions are reversed
            and the holdings go back to how they were.
          </p>
          {undo.isError && (
            <p role="alert" className="whitespace-pre-line text-sm text-loss">
              {errorMessage(undo.error)}
            </p>
          )}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button variant="danger" disabled={undo.isPending}
              onClick={() => undo.mutate(batch.id, { onSuccess: close })}>Confirm undo</Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}

export function PastImports() {
  const imports = useImports();
  const accounts = useAccounts();
  const [undoing, setUndoing] = useState<ImportBatch | null>(null);
  const accountName = (id: string) => accounts.data?.find((a) => a.id === id)?.name ?? id;

  return (
    <Card title="Past imports">
      {imports.isPending && <Skeleton className="h-16" />}
      {imports.isError && <ErrorState error={imports.error} onRetry={() => imports.refetch()} />}
      {imports.data?.length === 0 && <EmptyState title="Nothing imported yet" />}
      {imports.data && imports.data.length > 0 && (
        <div className="overflow-x-auto">
          <table aria-label="Past imports" className="w-full text-sm">
            <thead className="text-left text-[11px] uppercase tracking-wide text-muted">
              <tr><th className="py-2 pr-3">Date</th><th className="pr-3">Account</th>
                <th className="pr-3">File</th><th className="pr-3">Status</th><th /></tr>
            </thead>
            <tbody>
              {imports.data.map((b) => (
                <tr key={b.id} className="border-t border-line">
                  <td className="py-2 pr-3">{formatDate(b.committed_at.slice(0, 10))}</td>
                  <td className="pr-3">{accountName(b.account_id)}</td>
                  <td className="pr-3">{b.file_name}</td>
                  <td className="pr-3">
                    <Badge tone={b.undone_at ? "muted" : "info"}>{b.undone_at ? "Undone" : "Imported"}</Badge>
                  </td>
                  <td className="text-right">
                    {!b.undone_at && (
                      <button type="button" onClick={() => setUndoing(b)}
                        className="min-h-11 rounded-[3px] border border-line px-3 py-0.5 text-xs text-fg hover:bg-surface-alt md:min-h-0 md:px-2">Undo</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <UndoDialog batch={undoing} onClose={() => setUndoing(null)} />
    </Card>
  );
}

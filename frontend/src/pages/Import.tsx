import { type ChangeEvent, useState } from "react";
import { Link } from "react-router";
import type { AssetClass, HoldingsUpload } from "../api/client";
import { useAccounts, useCommitHoldings, usePreviewHoldings } from "../api/queries";
import { Card } from "../components/Card";
import { SelectField } from "../components/Field";
import { PageHeader } from "../components/PageHeader";
import { ErrorState } from "../components/States";
import { HoldingsPreview } from "./import/HoldingsPreview";
import { PastImports } from "./import/PastImports";

/** The file's bytes as base64, without the data-URL prefix. */
function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ""));
    reader.onerror = () => reject(reader.error ?? new Error("Could not read the file"));
    reader.readAsDataURL(file);
  });
}

export default function Import() {
  const accounts = useAccounts();
  const preview = usePreviewHoldings();
  const commit = useCommitHoldings();
  const [accountId, setAccountId] = useState("");
  const [file, setFile] = useState<{ name: string; base64: string } | null>(null);
  const [readError, setReadError] = useState<string>();
  const [assetClasses, setAssetClasses] = useState<Record<string, AssetClass>>({});

  const options = [
    { value: "", label: "Choose an account" },
    ...(accounts.data ?? []).filter((a) => a.account_type === "DEMAT")
      .map((a) => ({ value: a.id, label: a.name })),
  ];

  function body(account: string, f: { name: string; base64: string },
                classes: Record<string, AssetClass>): HoldingsUpload {
    return { account_id: account, file_name: f.name, content_base64: f.base64, asset_classes: classes };
  }

  function reset() {
    commit.reset();
    preview.reset();
    setAssetClasses({});
  }

  function runPreview(account: string, f: typeof file, classes: Record<string, AssetClass>) {
    if (account && f) preview.mutate(body(account, f, classes));
    else preview.reset();
  }

  function pickAccount(account: string) {
    reset();
    setAccountId(account);
    runPreview(account, file, {});
  }

  async function pickFile(e: ChangeEvent<HTMLInputElement>) {
    const picked = e.target.files?.[0];
    reset();
    setReadError(undefined);
    if (!picked) { setFile(null); return; }
    try {
      const next = { name: picked.name, base64: await readBase64(picked) };
      setFile(next);
      runPreview(accountId, next, {});
    } catch (err) {
      setFile(null);
      setReadError(err instanceof Error ? err.message : "Could not read the file");
    }
  }

  function pickAssetClass(isin: string, assetClass: AssetClass) {
    const next = { ...assetClasses, [isin]: assetClass };
    setAssetClasses(next);
    if (accountId && file) preview.mutate(body(accountId, file, next));
  }

  return (
    <>
      <PageHeader title="Import holdings" />
      <div className="space-y-4">
        <Card>
          <div className="grid gap-3 md:grid-cols-2">
            <SelectField label="Account" value={accountId} options={options}
              onChange={(e) => pickAccount(e.target.value)} />
            <div>
              <label htmlFor="holdings-file" className="text-[11px] font-medium uppercase tracking-wide text-muted">Holdings report (.xlsx)</label>
              <input id="holdings-file" type="file" accept=".xlsx" onChange={pickFile}
                className="mt-1 block w-full text-sm text-fg" />
            </div>
          </div>
        </Card>

        {readError && <ErrorState error={new Error(readError)} />}
        {preview.isError && <ErrorState error={preview.error} />}
        {commit.isError && <ErrorState error={commit.error} />}

        {commit.data ? (
          <Card>
            <p className="font-medium">Imported {commit.data.transaction_count} holdings</p>
            <Link to="/holdings" className="mt-2 inline-block text-sm text-accent underline">
              View holdings
            </Link>
          </Card>
        ) : preview.data && file && (
          <HoldingsPreview preview={preview.data} committing={commit.isPending}
            onAssetClass={pickAssetClass}
            onImport={() => commit.mutate(body(accountId, file, assetClasses))} />
        )}

        <PastImports />
      </div>
    </>
  );
}

export interface Origin { to: string; label: string }

const TITLES: Record<string, string> = {
  "/": "Dashboard", "/holdings": "Holdings", "/accounts": "Accounts", "/transactions": "Transactions",
  "/import": "Import", "/setup": "Setup",
};

/** The back target for a link followed from `pathname`, labelled with that page's title. */
export function originFor(pathname: string, accounts?: { id: string; name: string }[], label?: string): Origin {
  if (label) return { to: pathname, label };
  const account = /^\/accounts\/([^/]+)$/.exec(pathname);
  if (account) {
    const id = decodeURIComponent(account[1]);
    return { to: pathname, label: accounts?.find((a) => a.id === id)?.name ?? "Account" };
  }
  return { to: pathname, label: TITLES[pathname] ?? "Back" };
}

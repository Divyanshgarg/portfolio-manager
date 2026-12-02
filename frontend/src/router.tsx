import type { RouteObject } from "react-router";
import { AppShell } from "./components/AppShell";
import Account from "./pages/Account";
import Accounts from "./pages/Accounts";
import Dashboard from "./pages/Dashboard";
import Holdings from "./pages/Holdings";
import Import from "./pages/Import";
import Instrument from "./pages/Instrument";
import NotFound from "./pages/NotFound";
import Setup from "./pages/Setup";
import Transactions from "./pages/Transactions";

export const routes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <Dashboard /> },
      { path: "holdings", element: <Holdings /> },
      { path: "accounts", element: <Accounts /> },
      { path: "accounts/:id", element: <Account /> },
      { path: "instruments/:id", element: <Instrument /> },
      { path: "transactions", element: <Transactions /> },
      { path: "import", element: <Import /> },
      { path: "setup", element: <Setup /> },
      { path: "*", element: <NotFound /> },
    ],
  },
];

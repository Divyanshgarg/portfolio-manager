import type { RouteObject } from "react-router";
import { AppShell } from "./components/AppShell";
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
      { path: "instruments/:id", element: <Instrument /> },
      { path: "transactions", element: <Transactions /> },
      { path: "import", element: <Import /> },
      { path: "setup", element: <Setup /> },
      { path: "*", element: <NotFound /> },
    ],
  },
];

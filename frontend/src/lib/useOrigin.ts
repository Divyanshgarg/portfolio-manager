import { useLocation, useMatch } from "react-router";
import { useAccounts, useInstruments } from "../api/queries";
import { type Origin, originFor } from "./origin";

/** The `from` for a link followed from the current page; on an instrument page the label is its name. */
export function useOrigin(): Origin {
  const here = useLocation().pathname;
  const accounts = useAccounts().data;
  const instruments = useInstruments().data;
  const openId = useMatch("/instruments/:id")?.params.id;
  const name = openId === undefined ? undefined : instruments?.find((i) => i.id === decodeURIComponent(openId))?.name;
  return originFor(here, accounts, name);
}

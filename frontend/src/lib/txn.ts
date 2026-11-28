import type { Transaction } from "../api/client";
import { corporateActionText } from "./labels";
import { DASH, formatINR, formatPrice, formatQty, signOf } from "./money";

/** The one-line "what happened" text shared by every transaction list. */
export function txnDetails(t: Transaction): string {
  const action = corporateActionText(t.txn_type, t.ratio_from, t.ratio_to);
  if (action !== null) return action;
  if (t.txn_type === "DIVIDEND" || t.txn_type === "INTEREST") return formatINR(t.gross_amount);
  if (signOf(t.quantity) === 0) return DASH;
  return `${formatQty(t.quantity)} @ ${formatPrice(t.price)}`;
}

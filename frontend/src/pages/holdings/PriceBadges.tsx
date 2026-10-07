import { Badge } from "../../components/Badge";

export function PriceBadges({ holding }: { holding: { price: string | null; stale: boolean; price_adjusted: boolean } }) {
  if (holding.price == null) return <Badge tone="muted">no price</Badge>;
  if (holding.price_adjusted) {
    return <Badge tone="info" title="Price carried across a bonus or split ex-date and scaled">adjusted</Badge>;
  }
  if (holding.stale) return <Badge tone="warning" title="Last price is more than 5 days old">stale</Badge>;
  return null;
}

import type { ClassWeight } from "../../api/client";
import { Card } from "../../components/Card";
import { toSlices } from "../../lib/chart";
import { useChartColors } from "../../lib/chartColors";
import { assetClassLabel } from "../../lib/labels";
import { formatINR, formatPct } from "../../lib/money";

export function AllocationBar({ classes }: { classes: ClassWeight[] }) {
  const slices = toSlices(classes);
  const { series } = useChartColors();
  return (
    <Card title="Allocation">
      <div aria-hidden="true" className="mb-4 flex h-2 gap-px overflow-hidden rounded-[2px]">
        {slices.map((s, i) => (
          <span key={s.key} style={{ flex: `${s.value} 0 0`, background: series[i % series.length] }} />
        ))}
      </div>
      <ul aria-label="Allocation" className="space-y-2 text-sm">
        {classes.map((c, i) => (
          <li key={c.asset_class} className="flex items-center gap-2">
            <span aria-hidden="true" className="h-2.5 w-2.5 rounded-[2px]" style={{ background: series[i % series.length] }} />
            <span className="flex-1 text-fg">{assetClassLabel(c.asset_class)}</span>
            <span className="tabular-nums text-strong">{formatINR(c.market_value)}</span>
            <span className="w-16 text-right tabular-nums text-muted">{formatPct(c.weight_pct)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

import { Cell, Pie, PieChart, ResponsiveContainer } from "recharts";
import type { ClassWeight } from "../../api/client";
import { Card } from "../../components/Card";
import { SLICE_COLORS, toSlices } from "../../lib/chart";
import { assetClassLabel } from "../../lib/labels";
import { formatINR, formatPct } from "../../lib/money";

export function AllocationDonut({ classes }: { classes: ClassWeight[] }) {
  const slices = toSlices(classes);
  return (
    <Card title="Allocation">
      <div className="grid items-center gap-4 sm:grid-cols-2">
        <div className="h-48">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie data={slices} dataKey="value" nameKey="name" innerRadius="60%" outerRadius="90%" isAnimationActive={false}>
                {slices.map((s, i) => <Cell key={s.key} fill={SLICE_COLORS[i % SLICE_COLORS.length]} />)}
              </Pie>
            </PieChart>
          </ResponsiveContainer>
        </div>
        <ul aria-label="Allocation" className="space-y-2 text-sm">
          {classes.map((c, i) => (
            <li key={c.asset_class} className="flex items-center gap-2">
              <span aria-hidden="true" className="h-3 w-3 rounded-sm" style={{ background: SLICE_COLORS[i % SLICE_COLORS.length] }} />
              <span className="flex-1">{assetClassLabel(c.asset_class)}</span>
              <span className="tabular-nums">{formatINR(c.market_value)}</span>
              <span className="w-16 text-right tabular-nums text-slate-500">{formatPct(c.weight_pct)}</span>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}

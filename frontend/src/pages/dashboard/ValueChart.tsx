import { useState } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useValuations } from "../../api/queries";
import { Card } from "../../components/Card";
import { RangeButtons } from "../../components/RangeButtons";
import { EmptyState, ErrorState, Skeleton } from "../../components/States";
import { useChartColors } from "../../lib/chartColors";
import { compactINR, toValueSeries, type ValueDatum } from "../../lib/chart";
import { formatDate, type Range, rangeStart } from "../../lib/dates";
import { DASH, formatINR } from "../../lib/money";

export function ValueTooltip({ active, payload }: { active?: boolean; payload?: { payload: ValueDatum }[] }) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-[4px] border border-line bg-surface p-2 text-xs text-fg shadow">
      <p className="font-medium">{formatDate(d.date)}</p>
      <p>Value {d.value === null ? DASH : formatINR(d.valueText)}</p>
      <p>Invested {formatINR(d.costText)}</p>
      {d.unpriced > 0 && <p>{d.unpriced} unpriced</p>}
    </div>
  );
}

export function ValueChart({ today }: { today: string }) {
  const [range, setRange] = useState<Range>("1Y");
  const series = useValuations(rangeStart(range, today), today);
  const colors = useChartColors();
  const tick = { fill: colors.axis, fontSize: 11 };

  return (
    <Card title="Value over time">
      <div className="mb-3 flex justify-end"><RangeButtons value={range} onChange={setRange} /></div>
      {series.isPending && <Skeleton className="h-72" />}
      {series.isError && <ErrorState error={series.error} onRetry={() => series.refetch()} />}
      {series.data && series.data.length === 0 && (
        <EmptyState title="No valuation history yet">Refresh prices, or run <code>ledger valuations rebuild</code>.</EmptyState>
      )}
      {series.data && series.data.length > 0 && (
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={toValueSeries(series.data)} margin={{ left: 8, right: 8 }}>
              <CartesianGrid stroke={colors.grid} vertical={false} />
              <XAxis dataKey="date" tick={tick} stroke={colors.grid} tickFormatter={(d: string) => formatDate(d)} minTickGap={40} tickMargin={10} />
              <YAxis tick={tick} stroke={colors.grid} tickFormatter={compactINR} width={72} />
              <Tooltip content={<ValueTooltip />} />
              <Area type="monotone" dataKey="value" name="Value" stroke={colors.line} fill={colors.accent} fillOpacity={0.12} />
              <Line type="stepAfter" dataKey="cost" name="Invested" stroke={colors.axis} dot={false} strokeDasharray="4 4" />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  );
}
